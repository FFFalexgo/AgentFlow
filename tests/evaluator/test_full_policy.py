"""Offline checks for generated full-policy packages and evaluator arm selection."""

import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from evaluator import Benchmark, BenchmarkResult, EvaluationGroup, Evaluator, PreparedCase
from evaluator import cli, evaluator as runtime
from evaluator.tools import EvaluatorTool
from executor.graph import PolicyGraph
from tests.evaluator.model_helpers import ScriptedModel
from tests.executor.runtime_helpers import node, write_package


@pytest.mark.parametrize("group", [
    "smart_dispute/cce0001", "tau2/telecom", "tau2/retail",
    "sop_bench/referral_abuse_detection_v2", "paystub",
])
def test_generated_package_preserves_source_and_execution_contract(tmp_path, group):
    source = Path("benchmark/graph") / group / "package"
    originals = {
        path.relative_to(source): path.read_bytes() for path in source.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"
    }
    destination = tmp_path / "generated"
    runtime._prepare_full_policy_package(PolicyGraph.load(source), destination)
    loaded = PolicyGraph.load(destination)
    original = json.loads(originals[Path("graph.json")])
    generated = json.loads(loaded.graph_path.read_text(encoding="utf-8"))
    policy = (source / "policy.md").read_text(encoding="utf-8")
    for node_id, value in generated["nodes"].items():
        prompt = original["nodes"][node_id]["prompt"]
        assert value["prompt"] == prompt + "\n\nFull policy reference:\n\n" + policy
        value["prompt"] = prompt
    assert generated == original
    if loaded.overlay_path is not None:
        original_overlay = json.loads(originals[Path("overlay.json")])
        overlay = json.loads(loaded.overlay_path.read_text(encoding="utf-8"))
        tools = list(dict.fromkeys(
            ref for value in original_overlay["nodes"].values() for ref in value.get("tools", [])
        ))
        if tools:
            for node_id, value in overlay["nodes"].items():
                assert value["tools"] == tools
                assert {k: v for k, v in value.items() if k != "tools"} == {
                    k: v for k, v in original_overlay["nodes"].get(node_id, {}).items() if k != "tools"
                }
            assert set(overlay["nodes"]) == set(original["nodes"])
        else:
            assert overlay["nodes"] == original_overlay["nodes"]
        overlay["nodes"] = original_overlay["nodes"]
        overlay["overlay_metadata"]["target_graph"] = original_overlay["overlay_metadata"]["target_graph"]
        assert overlay == original_overlay
    for relative, content in originals.items():
        assert (source / relative).read_bytes() == content
        if relative.name not in {"graph.json", "overlay.json"}:
            assert (destination / relative).read_bytes() == content


@pytest.mark.parametrize("policy", [None, "  \n"])
def test_full_policy_validation_rejects_missing_or_empty_policy(tmp_path, policy):
    source = write_package(tmp_path, nodes={"check": node("process")}, entries=["check"])
    if policy is not None:
        (source / "policy.md").write_text(policy, encoding="utf-8")
    with pytest.raises(ValueError, match="policy.md"):
        runtime._prepare_full_policy_package(PolicyGraph.load(source), tmp_path / "generated")
    assert not (tmp_path / "generated").exists()


def test_full_policy_cli_dry_run_opens_no_models_and_writes_no_package(monkeypatch, tmp_path, capsys):
    def forbidden(*args, **kwargs):
        raise AssertionError("Dry run must not open models or copy packages.")

    monkeypatch.setattr(runtime.ModelProvider, "open", forbidden)
    monkeypatch.setattr(runtime.shutil, "copytree", forbidden)
    assert cli.main([
        "--config", "benchmark/configs/smart_dispute.toml",
        "--set", 'agents=["agentflow_full_policy"]', "--set", "task_indices=[0]",
        "--set", f"output_dir='{tmp_path / 'run'}'", "--dry-run",
    ]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["agents"] == ["agentflow_full_policy"]
    assert settings["node_recursion_limit"] > 0
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("arms", [
    ("agentflow_full_policy",), ("baseline", "agentflow", "agentflow_full_policy", "agentflow_llm_routing"),
])
def test_evaluator_runs_generated_package_with_real_agentflow(monkeypatch, tmp_path, arms):
    source = write_package(
        tmp_path / "graphs" / "example",
        nodes={"first": node("process", next_nodes=["second"]), "second": node("process")},
        entries=["first"], node_tools={"second": ["tools/runtime_tools.py:lookup"]},
        tools_module='from executor.tool.tool import robust_tool\n\n@robust_tool("lookup")\ndef lookup() -> str:\n    """Read a fixture fact."""\n    return "fact"\n',
    )
    policy_path = source / "policy.md"
    policy_path.write_text("Original policy.", encoding="utf-8")
    models = []

    @contextmanager
    def open_models():
        responses = [AIMessage(content="", tool_calls=[{
            "name": f"Submit_Result_{name}", "args": {"summary": "Done."}, "id": name,
        }]) for name in ("first", "second")]
        if arms[len(models)] == "baseline":
            responses = [AIMessage(content="Done.")]
        elif arms[len(models)] == "agentflow_llm_routing":
            responses = [AIMessage(content="", tool_calls=[{
                "name": "LLMRouterStepResult", "args": {"status": "completed", "summary": "Done."}, "id": "result",
            }])]
        model = ScriptedModel(responses=responses)
        models.append(model)
        yield {"agent": model}

    provider = SimpleNamespace(
        model_ids={"agent": "offline"}, profile_key="aws", provenance={}, open=open_models,
    )
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Case(PreparedCase):
        def evaluate(self, report):
            return BenchmarkResult(execution_id=report.execution_id, score=float(report.status == "completed"))

    class Example(Benchmark):
        def cases(self):
            return [0, 1]

        def task_id(self, case):
            return "example"

        def native_ids(self, case):
            return {"index": 0, "trial": case}

        def prepare_case(self, case):
            return Case(text="Check.", tools=[EvaluatorTool(name="shared", func=lambda: "fact", description="Shared fact.")])

    class Batch(Evaluator):
        def prepare(self):
            return {"example": EvaluationGroup(("example",), [lambda models: Example()])}

    batch = Batch({
        "agents": arms, "graph_root": tmp_path / "graphs", "output_dir": tmp_path / "run",
        "workers": 1, "num_trials": 2, "node_recursion_limit": 12, "conversation_mode": "latest",
    })
    batch.validate()
    assert not (tmp_path / "run").exists()
    policy_path.write_text("Updated policy.", encoding="utf-8")
    rows = batch.run()
    assert [(row["agent"], row["trial"]) for row in rows] == [(arm, trial) for arm in arms for trial in (0, 1)]
    assert all(row["score"] == 1 for row in rows)
    generated = tmp_path / "run" / "agentflow_full_policy" / "example" / "package"
    for arm, model in zip(arms, models, strict=True):
        records = [row for row in rows if row["agent"] == arm]
        if arm == "baseline":
            assert all(row["graph_package"] is None for row in records)
            continue
        expected = generated if arm == "agentflow_full_policy" else source
        assert all(Path(row["graph_package"]) == expected for row in records)
        if arm == "agentflow_llm_routing":
            assert all(row["node_recursion_limit"] == 12 and row["conversation_mode"] == "full" for row in records)
            assert {"shared", "lookup", "LLMRouterStepResult"} == model._tool_names
            assert not (tmp_path / "run" / arm / "example" / "package").exists()
            continue
        assert all(row["node_recursion_limit"] == 12 and row["conversation_mode"] == "latest" for row in records)
        for messages in model._contexts:
            prompt = str(messages[0].content)
            assert "Execute this deterministic test node." in prompt
            assert ("Updated policy." in prompt) == (arm == "agentflow_full_policy")
            assert "Original policy." not in prompt
        assert {"shared", "lookup"} <= model._tool_names
    assert "Updated policy." not in (source / "graph.json").read_text(encoding="utf-8")
    assert len(list((tmp_path / "run" / "agentflow_full_policy").glob("*/package/graph.json"))) == 1
