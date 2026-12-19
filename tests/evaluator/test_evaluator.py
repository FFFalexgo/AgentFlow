"""Evaluator model selection, retries, ownership, persistence, and CLI reporting."""

import json
import logging
import subprocess
import sys
import warnings
from io import StringIO
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier, get_ident
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from evaluator import evaluator as runtime
from evaluator import cli
from evaluator import EvaluationGroup, Evaluator
from evaluator import AgentReport, Benchmark, BenchmarkResult, PreparedCase
from evaluator import ConversationMessage, ConversationTurn
from evaluator.tools import EvaluatorTool
from executor.graph import PolicyGraph
from provider import ModelProvider, ModelSelection, ProviderConfigurationError, ProviderSession
from tests.evaluator.model_helpers import ScriptedModel
from tests.evaluator.provider_helpers import role_provider
from tests.executor.runtime_helpers import node, write_package


def write_graph_root(root: Path) -> Path:
    """Synthetic packages named like the benchmark groups, so no real graph is loaded."""

    for group in ("cce0001", "referral_abuse_detection_v2"):
        package = write_package(root / group, nodes={"check": node("process")}, entries=["check"])
        (package / "policy.md").write_text("Policy.\n", encoding="utf-8")
    return root


@pytest.mark.parametrize("benchmark,overrides,group,expected,roles", [
    ("sop_bench", ["--set", "task_indices=[3, 1]"], "referral_abuse_detection_v2", ["3", "1"], {"agent", "hook"}),
    ("sop_bench", ["--benchmark=sop_bench", "--set", "task_indices=[3]"], "referral_abuse_detection_v2", ["3"], {"agent", "hook"}),
    ("smart_dispute", ["--set", "task_indices=[3, 1]"], "cce0001", ["3", "1"], {"agent", "hook", "simulator"}),
    ("smart_dispute", ["--set", 'task_ids=["p06_us_authorized_user_end"]'], "cce0001", ["5"], {"agent", "hook", "simulator"}),
])
def test_dry_run_resolves_tasks_and_roles_without_clients_or_output(monkeypatch, tmp_path, capsys, benchmark, overrides, group, expected, roles):
    def forbidden(*args, **kwargs):
        raise AssertionError("Dry run must not open model clients.")

    monkeypatch.setattr(runtime.ModelProvider, "open", forbidden)
    output = tmp_path / "output"
    assert cli.main([
        "--config", f"benchmark/configs/{benchmark}.toml", *overrides,
        "--set", f"graph_root='{write_graph_root(tmp_path / 'graphs')}'",
        "--set", f"output_dir='{output}'", "--dry-run",
    ]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["benchmark"] == benchmark
    assert settings["tasks"] == {group: expected}
    assert set(settings["models"]) == roles and not output.exists()


@pytest.mark.parametrize("source", ["config", "override"])
def test_cli_uses_explicit_provider_config_without_clients(monkeypatch, tmp_path, capsys, source):
    provider = "openrouter"
    def forbidden(*args, **kwargs):
        raise AssertionError("Dry run must not open model clients.")

    monkeypatch.setattr(runtime.ModelProvider, "open", forbidden)
    provider_path = tmp_path / "models.toml"
    provider_path.write_text(f"""
[models."test/model"]
provider = "{provider}"
reasoning_effort = "high"
[models."test/model".aliases.standard]

[role_defaults.agent]
model = "test/model"
alias = "standard"
""", encoding="utf-8")
    assignment = f"provider_config={json.dumps(str(provider_path))}"
    config_path = Path("benchmark/configs/sop_bench.toml")
    overrides = []
    if source == "config":
        text = config_path.read_text(encoding="utf-8")
        config_path = tmp_path / "benchmark.toml"
        config_path.write_text(f"{assignment}\n{text}", encoding="utf-8")
    else:
        overrides = ["--set", assignment]
    output = tmp_path / "output"

    assert cli.main([
        "--config", str(config_path), *overrides,
        "--set", 'agents=["baseline"]', "--set", 'models.agent={model="test/model", alias="standard"}',
        "--set", 'models.hook={model="test/model", alias="standard"}',
        "--set", f"output_dir={json.dumps(str(output))}", "--dry-run",
    ]) == 0

    settings = json.loads(capsys.readouterr().out)
    assert settings["provider_config"] == str(provider_path)
    assert settings["models"]["agent"]["provider"] == provider
    assert settings["models"]["agent"]["model_id"] == "test/model"
    assert not output.exists()


@pytest.mark.parametrize("permanent", [False, True])
def test_progress_publish_handles_temporary_file_lock(monkeypatch, tmp_path, permanent):
    batch = Evaluator({})
    batch.output_dir = tmp_path
    batch.progress = {"phase": "running"}
    destination = tmp_path / "progress.json"
    destination.write_text('{"phase": "pending"}', encoding="utf-8")
    replace = Path.replace
    attempts = 0

    def locked_replace(path, target):
        nonlocal attempts
        attempts += 1
        if permanent or attempts < 3:
            assert json.loads(destination.read_text()) == {"phase": "pending"}
            raise PermissionError("A reader has the progress file open.")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", locked_replace)
    monkeypatch.setattr(runtime, "sleep", lambda seconds: None)
    if permanent:
        with pytest.raises(PermissionError, match="reader"):
            batch.publish()
        assert attempts == 5
        assert json.loads(destination.read_text()) == {"phase": "pending"}
    else:
        batch.publish()
        assert json.loads(destination.read_text()) == batch.progress
        assert not (tmp_path / "progress.tmp").exists()


@pytest.mark.parametrize("use_cli", [False, True])
def test_global_workers_preserve_attempts_and_do_not_retry_valid_zero(monkeypatch, tmp_path, capsys, use_cli):
    barrier = Barrier(2, timeout=10)
    counts, opened, closed = Counter(), [], []

    class OwnedModel(ScriptedModel):
        owner: int

    @contextmanager
    def open_models():
        warnings.warn(
            "reasoning_effort is not supported for model fixture; ignoring.",
            UserWarning,
        )
        model = OwnedModel(responses=[], owner=get_ident())
        opened.append(model)
        try:
            yield {"agent": model}
        finally:
            assert model.owner == get_ident()
            closed.append(model)

    class Case(PreparedCase):
        def evaluate(self, report):
            if self.text == "retry" and counts[self.text] == 2:
                raise ValueError("Scripted scoring failure")
            return BenchmarkResult(execution_id=report.execution_id, score=0 if self.text == "zero" else 1)

    class Example(Benchmark):
        def __init__(self, name):
            self.name = name
            counts[name] += 1
            if counts[name] == 1:
                barrier.wait()

        def cases(self):
            return [self.name]

        def task_id(self, case):
            return case

        def prepare_case(self, case):
            return Case(text=case, tools=[])

    class Agent:
        def __init__(self, *, provider_session, **kwargs):
            self.model = provider_session.resolve(provider_session.default("agent"), scope="test/baseline").model

        async def run(self, request, tools):
            assert self.model.owner == get_ident()
            assert runtime.current_runtime_event_context().startswith(
                f"baseline/example/{request.text} (attempt "
            )
            if request.text == "retry" and counts["retry"] == 1:
                raise RuntimeError("Scripted agent failure")
            return AgentReport(execution_id=request.execution_id, status="completed")

    monkeypatch.setattr(runtime, "BaselineDeepAgent", Agent)
    provider = role_provider(open_models)
    names = ("retry", "zero")
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Batch(Evaluator):
        def prepare(self):
            return {
                "example": EvaluationGroup(names, [lambda name=name, **_: Example(name) for name in names], provenance={
                    "models": {"agent": {"model": "not-the-selected-model"}},
                    "native_source": "example",
                }),
            }

        def preflight(self):
            warnings.warn(
                "reasoning_effort is not supported for model fixture; ignoring.",
                UserWarning,
            )

    config = {"output_dir": tmp_path, "agents": ("baseline",), "workers": 2, "max_retries": 2}
    batch = Batch(config)
    with pytest.warns(UserWarning, match="reasoning_effort is not supported") as caught:
        rows = cli.run_with_progress(batch) if use_cli else batch.run()
    reasoning_warnings = [item for item in caught if "reasoning_effort is not supported" in str(item.message)]
    assert len(reasoning_warnings) == 1
    captured = capsys.readouterr()
    printed = captured.out
    if use_cli:
        assert "Batch finished: 2/2 tasks finished" in printed
        assert printed.count(" completed | score=") == 2
        assert "baseline/example/retry completed | score=100.00%" in printed
        assert "baseline/example/zero completed | score=0.00%" in printed
    else:
        assert printed == ""
    assert [row["score"] for row in rows] == [1, 0]
    assert counts == {"retry": 3, "zero": 1}
    # One pre-run model check session plus four job attempts.
    assert len(opened) == len(closed) == 5
    records = [json.loads(path.read_text()) for path in tmp_path.glob("baseline/job_*/attempt_*/execution_*/result.json")]
    assert len(records) == len({record["execution_id"] for record in records}) == 4
    settings = json.loads((tmp_path / "run_settings.json").read_text())
    for record in records:
        assert record["models"] == settings["models"]
        assert record["native_source"] == record["group"]
    first = json.loads((tmp_path / "first_attempt_summary.json").read_text())
    assert [row["score"] for row in first] == [0, 0]
    progress = json.loads((tmp_path / "progress.json").read_text())
    assert progress["phase"] == "finished"
    assert [len(job["attempts"]) for job in progress["jobs"]] == [3, 1]
    with pytest.raises(FileExistsError):
        Batch(config).run()


def test_rich_progress_reports_events_status_and_task_completions(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")
    output = StringIO()
    console = cli.Console(
        file=output,
        force_terminal=True,
        force_interactive=True,
        color_system=None,
        width=120,
    )
    running = {
        "agent": "agentflow",
        "group": "paystub",
        "job": 0,
        "task_id": "1",
        "state": "running",
        "attempts": [{"attempt": 1, "state": "running"}],
    }
    finished = {
        "agent": "agentflow",
        "group": "paystub",
        "job": 1,
        "task_id": "2",
        "state": "finished",
        "failed": False,
        "attempts": [{
            "attempt": 1,
            "state": "finished",
            "outcomes": [{"score": 0.5}],
        }],
    }
    monkeypatch.setattr(cli, "Console", lambda **kwargs: console)
    display = cli.ProgressDisplay()

    with runtime._runtime_event_context("agentflow/paystub/1", attempt=1):
        with cli._route_runtime_events(display):
            warnings.warn("hook recovered", UserWarning)
            logger = logging.getLogger("test.evaluator.progress")
            logger.warning("repeated hook warning")
            logger.warning("repeated hook warning")
    display.update({"jobs": [running, finished]})
    running.update(
        state="finished",
        failed=False,
        attempts=[{
            "attempt": 1,
            "state": "finished",
            "outcomes": [{"score": 1.0}],
        }],
    )
    display.update({"jobs": [running, finished]})
    display.stop()

    rendered = output.getvalue()
    assert "Evaluator" in rendered
    assert "1/2" in rendered and "2/2" in rendered
    assert "Runtime events" in rendered
    assert "Status:" in rendered
    assert "WARNING" in rendered
    assert "[agentflow/paystub/1 (attempt 1)]" in rendered
    assert "UserWarning" in rendered
    assert "progress:" in rendered
    assert "hook recovered" in rendered
    assert "repeated hook warning" in rendered
    assert "(x2)" in rendered
    assert "running=1" in rendered
    assert "retrying=0" not in rendered
    assert "score=50.00%" in rendered
    assert "score=75.00%" in rendered


def test_runner_failure_is_saved_and_not_reported_as_success(monkeypatch, tmp_path):
    checked = []

    @contextmanager
    def open_models():
        # The pre-run check succeeds; later per-job construction fails.
        if checked:
            raise ValueError("Model construction failed")
        checked.append(True)
        yield {"agent": ScriptedModel(responses=[])}

    provider = role_provider(open_models)
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Broken(Evaluator):
        def prepare(self):
            return {"broken": EvaluationGroup(("task",), [lambda **_: None], provenance={
                "models": {"agent": {"model": "not-the-selected-model"}},
                "native_source": "broken",
            })}

    batch = Broken({"output_dir": tmp_path, "agents": ("baseline",), "max_retries": 1})
    with pytest.raises(RuntimeError, match="runner errors"):
        batch.run()
    progress = json.loads((tmp_path / "progress.json").read_text())
    assert progress["phase"] == "failed" and len(progress["jobs"][0]["attempts"]) == 2
    failures = list(tmp_path.glob("baseline/job_0/attempt_*/failure.json"))
    assert len(failures) == 2
    for path in failures:
        failure = json.loads(path.read_text())
        assert failure["models"] == batch.settings["models"]
        assert failure["native_source"] == "broken"


@pytest.mark.parametrize("source", ["report", "agent", "provider"])
def test_non_retryable_failure_does_not_restart_case(monkeypatch, tmp_path, source):
    class TerminalError(RuntimeError):
        retryable = False

    checked = []

    @contextmanager
    def open_models():
        # The first session is the pre-run model check.
        if source == "provider" and checked:
            raise TerminalError("Request retries exhausted.")
        checked.append(True)
        yield {"agent": ScriptedModel(responses=[])}

    class Case(PreparedCase):
        def evaluate(self, report):
            return BenchmarkResult(execution_id=report.execution_id, score=0)

    class Example(Benchmark):
        def cases(self):
            return ["task"]

        def task_id(self, case):
            return case

        def prepare_case(self, case):
            return Case(text=case, tools=[])

    class Agent:
        def __init__(self, *args, **kwargs):
            pass

        async def run(self, request, tools):
            if source == "agent":
                raise TerminalError("Request retries exhausted.")
            return AgentReport(
                execution_id=request.execution_id, status="needs_review",
                diagnostics={"retryable": False},
            )

    monkeypatch.setattr(runtime, "BaselineDeepAgent", Agent)
    provider = role_provider(open_models)
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Batch(Evaluator):
        def prepare(self):
            return {"example": EvaluationGroup(("task",), [lambda **_: Example()])}

    batch = Batch({"output_dir": tmp_path, "agents": ("baseline",), "max_retries": 3})
    if source == "provider":
        with pytest.raises(RuntimeError, match="runner errors"):
            batch.run()
    else:
        batch.run()
    progress = json.loads((tmp_path / "progress.json").read_text())
    attempts = progress["jobs"][0]["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["failed"] is True
    assert attempts[0]["retryable"] is False


@pytest.mark.parametrize("response", [
    AIMessage(content=""),
    AIMessage(content="", invalid_tool_calls=[dict(name="lookup", args="{", id="invalid", error="Invalid JSON")]),
])
def test_non_retryable_baseline_failure_cannot_become_a_retry_success(monkeypatch, tmp_path, response):
    opened = []
    checked = []

    class Model(ScriptedModel):
        def _generate(self, messages, **kwargs):
            if isinstance(response, Exception) and len(opened) == 1:
                raise response
            return super()._generate(messages, **kwargs)

    @contextmanager
    def open_models():
        if not checked:
            # The first session is the pre-run model check.
            checked.append(True)
            yield {"agent": Model(responses=[])}
            return
        reply = response if isinstance(response, AIMessage) and not opened else AIMessage(content="Done.")
        model = Model(responses=[reply])
        opened.append(model)
        yield {"agent": model}

    class Case(PreparedCase):
        def conversation(self):
            return [ConversationMessage(role="user", content="Help please.")]

        def customer_turn(self, message):
            return ConversationTurn(reply="Continue.", status="active" if message is None else "completed")

        def evaluate(self, report):
            return BenchmarkResult(execution_id=report.execution_id, score=float(report.status == "completed"))

    class Example(Benchmark):
        def cases(self):
            return ["task"]

        def task_id(self, case):
            return case

        def prepare_case(self, case):
            return Case(tools=[])

    provider = role_provider(open_models)
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Batch(Evaluator):
        def prepare(self):
            return {"example": EvaluationGroup(("task",), [lambda **_: Example()])}

    batch = Batch({"output_dir": tmp_path, "agents": ("baseline",), "max_retries": 3})
    rows = batch.run()
    attempts = batch.progress["jobs"][0]["attempts"]
    assert len(opened) == len(attempts) == 1
    assert attempts[0]["failed"] is True and attempts[0]["retryable"] is False
    assert rows[0]["score"] == 0 and rows[0]["status"] == "failed"
    assert json.loads((tmp_path / "first_attempt_summary.json").read_text()) == rows


LOOKUP_TOOLS = (
    'from executor.tool.tool_utils import robust_tool\n\n'
    '@robust_tool("lookup")\n'
    'def lookup() -> str:\n'
    '    """Read a fixture fact."""\n'
    '    return "fact"\n'
)


@pytest.mark.parametrize("tool_kinds", [(), ("local", "mcp")])
def test_generated_package_preserves_source_and_execution_contract(tmp_path, tool_kinds):
    options = {}
    if "local" in tool_kinds:
        options.update(node_local_tools={"second": ["tools/runtime_tools.py:lookup"]}, tools_module=LOOKUP_TOOLS)
    if "mcp" in tool_kinds:
        options.update(node_mcp_tools={"third": ["calc:add"]})
    source = write_package(
        tmp_path / "source", entries=["first"], **options,
        nodes={
            "first": node("process", next_nodes=["second"]),
            "second": node("process", next_nodes=["third"]),
            "third": node("process"),
        },
    )
    (source / "policy.md").write_text("Original policy.\n", encoding="utf-8")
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
        broadcast = {}
        for key in ("local_tools", "mcp_tools"):
            entries: dict[str, Any] = {}
            for value in original_overlay["nodes"].values():
                for entry in value.get(key, []):
                    entries.setdefault(entry["tool_reference"], entry)
            if entries:
                broadcast[key] = list(entries.values())
        if broadcast:
            for node_id, value in overlay["nodes"].items():
                assert value == {**original_overlay["nodes"].get(node_id, {}), **broadcast}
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

    graphs = tmp_path / "graphs"
    package = write_package(graphs / "cce0001", nodes={"check": node("process")}, entries=["check"])
    (package / "policy.md").write_text("Original policy.\n", encoding="utf-8")
    monkeypatch.setattr(runtime.ModelProvider, "open", forbidden)
    monkeypatch.setattr(runtime.shutil, "copytree", forbidden)
    assert cli.main([
        "--config", "benchmark/configs/smart_dispute.toml",
        "--set", 'agents=["agentflow_full_policy"]', "--set", "task_indices=[0]",
        "--set", f"graph_root='{graphs}'",
        "--set", f"output_dir='{tmp_path / 'run'}'", "--dry-run",
    ]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["agents"] == ["agentflow_full_policy"]
    assert settings["node_recursion_limit"] > 0
    assert not (tmp_path / "run").exists()


def test_evaluator_runs_generated_package_with_real_agentflow(monkeypatch, tmp_path):
    arms = ("baseline", "agentflow", "agentflow_full_policy", "agentflow_llm_routing")
    source = write_package(
        tmp_path / "graphs" / "example",
        nodes={"first": node("process", next_nodes=["second"]), "second": node("process")},
        entries=["first"], node_local_tools={"second": ["tools/runtime_tools.py:lookup"]},
        tools_module=LOOKUP_TOOLS,
    )
    policy_path = source / "policy.md"
    policy_path.write_text("Original policy.", encoding="utf-8")
    models = []
    checked = []

    @contextmanager
    def open_models():
        if not checked:
            # The first session is the pre-run model check.
            checked.append(True)
            yield {"agent": ScriptedModel(responses=[])}
            return
        responses = [AIMessage(content="", tool_calls=[{
            "name": f"Submit_Result_{name}", "args": {}, "id": name,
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

    provider = role_provider(open_models)
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Case(PreparedCase):
        def evaluate(self, report):
            return BenchmarkResult(execution_id=report.execution_id, score=float(report.status == "completed"))

    class Example(Benchmark):
        def cases(self):
            return [0]

        def task_id(self, case):
            return "example"

        def native_ids(self, case):
            return {"index": 0}

        def prepare_case(self, case):
            return Case(text="Check.", tools=[EvaluatorTool(name="shared", func=lambda: "fact", description="Shared fact.")])

    class Batch(Evaluator):
        def prepare(self):
            return {"example": EvaluationGroup(("example",), [lambda **_: Example()])}

    batch = Batch({
        "agents": arms, "graph_root": tmp_path / "graphs", "output_dir": tmp_path / "run",
        "workers": 1, "node_recursion_limit": 12, "conversation_mode": "latest",
    })
    batch.validate()
    assert not (tmp_path / "run").exists()
    policy_path.write_text("Updated policy.", encoding="utf-8")
    rows = batch.run()
    assert [row["agent"] for row in rows] == list(arms)
    assert all(row["score"] == 1 for row in rows)
    generated = tmp_path / "run" / "agentflow_full_policy" / "package"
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
            assert not (tmp_path / "run" / arm / "package").exists()
            continue
        assert all(row["node_recursion_limit"] == 12 and row["conversation_mode"] == "latest" for row in records)
        for messages in model._contexts:
            prompt = str(messages[0].content)
            assert "Execute this deterministic test node." in prompt
            assert ("Updated policy." in prompt) == (arm == "agentflow_full_policy")
            assert "Original policy." not in prompt
        assert {"shared", "lookup"} <= model._tool_names
    assert "Updated policy." not in (source / "graph.json").read_text(encoding="utf-8")
    assert len(list((tmp_path / "run" / "agentflow_full_policy").glob("package/graph.json"))) == 1


MODEL_CONFIG = """
[models."global.amazon.nova-2-lite-v1:0"]
provider = "bedrock"
max_tokens = 1
[models."global.amazon.nova-2-lite-v1:0".aliases.standard]
[models."global.amazon.nova-2-lite-v1:0".aliases.others]
max_tokens = 3

[models.gemma-endpoint]
provider = "sagemaker"
max_tokens = 4
[models.gemma-endpoint.aliases.standard]

[models.hook-endpoint]
provider = "sagemaker"
max_tokens = 2
[models.hook-endpoint.aliases.standard]

[models."global.anthropic.claude-sonnet-5"]
provider = "bedrock"
thinking = { type = "adaptive" }
[models."global.anthropic.claude-sonnet-5".aliases.standard]

[models."openai/gpt-5.6-luna"]
provider = "openrouter"
reasoning_effort = "high"
[models."openai/gpt-5.6-luna".aliases.standard]

[role_defaults.agent]
model = "global.amazon.nova-2-lite-v1:0"
alias = "standard"
[role_defaults.hook]
model = "global.amazon.nova-2-lite-v1:0"
alias = "standard"
[role_defaults.others]
model = "global.amazon.nova-2-lite-v1:0"
alias = "others"
"""


@pytest.fixture
def aws(monkeypatch):
    """Replace AWS clients and models with records of the arguments they receive."""
    import provider.aws_service.settings as settings
    import provider.aws_service.bedrock as bedrock
    import provider.aws_service.sagemaker as sagemaker

    clients = []

    class ConfiguredModel(ScriptedModel):
        model_id: str
        parameters: dict

    class Client:
        def __init__(self, kind):
            self.kind, self.closed = kind, False
            self.meta = SimpleNamespace(region_name="us-east-1" if kind == "bedrock" else "us-west-2")
            clients.append(self)

        def close(self):
            self.closed = True

    monkeypatch.setattr(settings, "load_aws_settings", lambda *args: settings.AWSSettings(
        bedrock_runtime_region="us-east-1", sagemaker_runtime_region="us-west-2",
    ))
    monkeypatch.setattr(bedrock.boto3, "Session", lambda: SimpleNamespace(get_credentials=lambda: object()))
    monkeypatch.setattr(bedrock, "create_bedrock_client", lambda settings, **kwargs: Client("bedrock"))
    monkeypatch.setattr(sagemaker, "create_sagemaker_client", lambda settings, **kwargs: Client("sagemaker"))
    monkeypatch.setattr(bedrock, "create_bedrock_model", lambda *, model_id, client, model_kwargs: ConfiguredModel(
        responses=[], model_id=model_id, provider_name=client.kind, parameters=model_kwargs,
    ))
    monkeypatch.setattr(sagemaker, "create_sagemaker_chat_model", lambda *, endpoint_name, client, model_kwargs: ConfiguredModel(
        responses=[], model_id=endpoint_name, provider_name=client.kind, parameters=model_kwargs,
    ))
    return clients


def write_model_config(tmp_path, text=MODEL_CONFIG):
    path = tmp_path / "agents.toml"
    path.write_text(text, encoding="utf-8")
    return path


def create_evaluator(tmp_path, *, roles=("agent", "simulator", "judge"), models=None, config_text=MODEL_CONFIG):
    class Example(Evaluator):
        model_roles = roles

        def prepare(self):
            return {"example": EvaluationGroup(("task",), [lambda **_: pytest.fail("Validation must not execute benchmarks.")])}

    batch = Example({
        "provider_config": write_model_config(tmp_path, config_text),
        "models": {
            role: {"model": choice, "alias": "standard"} if isinstance(choice, str) else choice
            for role, choice in (models or {}).items()
        },
        "agents": ("baseline",),
    })
    batch.validate()
    return batch


def test_validate_rejects_multiple_groups(tmp_path):
    class Example(Evaluator):
        def prepare(self):
            return {name: EvaluationGroup(("task",), [lambda **_: None]) for name in ("a", "b")}

    batch = Example({"provider_config": write_model_config(tmp_path), "agents": ("baseline",)})
    with pytest.raises(ValueError, match="exactly one group"):
        batch.validate()


def resolve_roles(service, session):
    return {
        role: session.resolve(selection, scope=f"evaluator/{role}").model
        for role, selection in service.model_selections.items()
    }


@pytest.mark.parametrize("provider", ["codex", "openrouter"])
def test_non_aws_selection_does_not_import_optional_providers(tmp_path, provider):
    root = Path(__file__).resolve().parents[2]
    config = write_model_config(tmp_path, f"""
[models."test/model"]
provider = "{provider}"
reasoning_effort = "high"
[models."test/model".aliases.standard]

[role_defaults.agent]
model = "test/model"
alias = "standard"
[role_defaults.hook]
model = "test/model"
alias = "standard"
""")
    probe = """
import importlib.abc
import sys

class BlockOptionalProviders(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith((
            "provider.openrouter_provider", "langchain_openrouter", "openrouter",
            "provider.codex_provider", "openai_codex",
        )):
            raise AssertionError(f"Model selection requires {fullname}")

sys.path.insert(0, "src")
sys.meta_path.insert(0, BlockOptionalProviders())
import executor.runtime
from evaluator import EvaluationGroup, Evaluator

class Example(Evaluator):
    def prepare(self):
        return {"example": EvaluationGroup(("task",), [lambda **_: None])}

service = Example({"provider_config": sys.argv[1], "agents": ["baseline"]})
assert set(service.validate()["models"]) == {"agent", "hook"}
"""
    result = subprocess.run(
        [sys.executable, "-c", probe, str(config)],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert result.returncode == 0, result.stderr


def test_evaluator_resolves_openrouter_role_with_configured_reasoning(monkeypatch, tmp_path):
    pytest.importorskip("langchain_openrouter")
    import provider.openrouter_provider.model as openrouter

    calls = []
    create_model = openrouter.create_openrouter_model

    def create(model_name, reasoning_effort, **kwargs):
        calls.append((model_name, reasoning_effort))
        return create_model(model_name, reasoning_effort, **kwargs)

    monkeypatch.setattr(openrouter, "create_openrouter_model", create)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture-key")
    monkeypatch.setattr(
        "provider.aws_service.settings.load_aws_settings",
        lambda *args: pytest.fail("OpenRouter must not load AWS settings."),
    )
    config = """
[models."google/gemma-4-26b-a4b-it"]
provider = "openrouter"
reasoning_effort = "high"
[models."google/gemma-4-26b-a4b-it".aliases.standard]

[role_defaults.agent]
model = "google/gemma-4-26b-a4b-it"
alias = "standard"
[role_defaults.hook]
model = "google/gemma-4-26b-a4b-it"
alias = "standard"
"""
    service = create_evaluator(
        tmp_path,
        roles=("agent",),
        config_text=config,
    )

    agent = {
        "model": "google/gemma-4-26b-a4b-it",
        "alias": "standard",
        "provider": "openrouter",
        "model_id": "google/gemma-4-26b-a4b-it",
        "params": {"reasoning_effort": "high"},
        "region": None,
    }
    assert service.settings["models"] == {"agent": agent, "hook": agent}
    with service.provider.open() as session:
        resolve_roles(service, session)
    assert calls == [("google/gemma-4-26b-a4b-it", "high")] * 2


def test_each_role_uses_its_default_model_and_alias(aws, tmp_path):
    service = create_evaluator(tmp_path, roles=("agent", "judge"))
    assert not aws
    assert isinstance(service.provider, ModelProvider)
    assert service.settings["models"]["judge"] == {
        "model": "global.amazon.nova-2-lite-v1:0", "alias": "others", "provider": "bedrock",
        "model_id": "global.amazon.nova-2-lite-v1:0", "params": {"max_tokens": 3}, "region": "us-east-1",
    }
    with service.provider.open() as session:
        models = resolve_roles(service, session)
        assert {
            role: (model.model_id, model.provider_name, model.parameters)
            for role, model in models.items()
        } == {
            "agent": ("global.amazon.nova-2-lite-v1:0", "bedrock", {"max_tokens": 1}),
            "hook": ("global.amazon.nova-2-lite-v1:0", "bedrock", {"max_tokens": 1}),
            "judge": ("global.amazon.nova-2-lite-v1:0", "bedrock", {"max_tokens": 3}),
        }
        assert models["agent"] is not models["judge"]
    assert len(aws) == 1 and aws[0].closed


def test_selections_pick_models_and_mixed_providers_get_separate_clients(aws, tmp_path):
    service = create_evaluator(
        tmp_path,
        roles=("agent", "simulator"), models={"agent": "gemma-endpoint", "simulator": "global.anthropic.claude-sonnet-5"},
    )
    assert {role: value["model_id"] for role, value in service.settings["models"].items()} == {
        "agent": "gemma-endpoint", "hook": "global.amazon.nova-2-lite-v1:0",
        "simulator": "global.anthropic.claude-sonnet-5",
    }
    assert service.settings["models"]["agent"]["region"] == "us-west-2"
    with service.provider.open() as session:
        models = resolve_roles(service, session)
        assert (models["agent"].model_id, models["agent"].provider_name, models["agent"].parameters) == (
            "gemma-endpoint", "sagemaker", {"max_tokens": 4},
        )
        assert (models["simulator"].model_id, models["simulator"].provider_name, models["simulator"].parameters) == (
            "global.anthropic.claude-sonnet-5", "bedrock", {"thinking": {"type": "adaptive"}},
        )
    assert sorted(client.kind for client in aws) == ["bedrock", "sagemaker"]
    assert all(client.closed for client in aws)


def test_openrouter_selection_does_not_change_aws_provenance(aws, tmp_path):
    hook = "global.amazon.nova-2-lite-v1:0"
    service = create_evaluator(
        tmp_path,
        roles=("agent", "judge"), models={"judge": "openai/gpt-5.6-luna", "hook": hook},
    )
    aws_only = create_evaluator(tmp_path, roles=("agent",), models={"hook": hook})

    assert service.settings["models"]["agent"] == aws_only.settings["models"]["agent"]
    assert service.settings["models"]["hook"] == aws_only.settings["models"]["hook"]
    assert service.settings["models"]["judge"]["region"] is None


def test_hooks_use_the_hook_default_unless_a_hook_model_is_selected(aws, tmp_path):
    default = create_evaluator(tmp_path, roles=("agent",), models={"agent": "gemma-endpoint"})
    assert default.settings["models"]["hook"]["model_id"] == "global.amazon.nova-2-lite-v1:0"

    selected = create_evaluator(
        tmp_path, roles=("agent",), models={"agent": "gemma-endpoint", "hook": "hook-endpoint"},
    )
    assert selected.settings["models"]["hook"]["model_id"] == "hook-endpoint"
    with selected.provider.open() as session:
        for role, model_id in (("agent", "gemma-endpoint"), ("hook", "hook-endpoint")):
            assert session.resolve(session.default(role), scope=f"run/{role}").metadata.model_id == model_id
    assert all(client.closed for client in aws)


def test_a_role_selects_a_model_and_an_alias(aws, tmp_path):
    nova = "global.amazon.nova-2-lite-v1:0"
    service = create_evaluator(
        tmp_path, roles=("agent",),
        models={"agent": {"model": nova, "alias": "others"}, "hook": {"model": nova, "alias": "standard"}},
    )
    assert service.settings["models"]["agent"]["alias"] == "others"
    assert service.settings["models"]["agent"]["params"] == {"max_tokens": 3}
    assert service.settings["models"]["hook"]["alias"] == "standard"
    assert service.settings["models"]["hook"]["params"] == {"max_tokens": 1}
    with service.provider.open() as session:
        assert session.resolve(session.default("agent"), scope="run/agent").metadata.alias == "others"
        assert session.resolve(session.default("hook"), scope="run/hook").metadata.alias == "standard"


@pytest.mark.parametrize("choice", ["global.amazon.nova-2-lite-v1:0", {"model": "global.amazon.nova-2-lite-v1:0"}])
def test_a_role_must_name_an_alias(choice):
    with pytest.raises(ValueError):
        Evaluator({"models": {"agent": choice}})


def test_unknown_alias_is_rejected(aws, tmp_path):
    with pytest.raises(ProviderConfigurationError, match="no alias 'missing'"):
        create_evaluator(
            tmp_path, roles=("agent",),
            models={"agent": {"model": "global.amazon.nova-2-lite-v1:0", "alias": "missing"}},
        )


def test_unbuildable_role_model_stops_the_run_before_any_job(monkeypatch, tmp_path):
    jobs = []

    class Example(Evaluator):
        def prepare(self):
            return {"example": EvaluationGroup(("task",), [lambda **_: jobs.append("job")])}

    def fail(self, selection, *, scope):
        raise ValueError("Model cannot be built")

    monkeypatch.setattr(ProviderSession, "resolve", fail)
    batch = Example({
        "provider_config": write_model_config(tmp_path), "agents": ("baseline",), "output_dir": tmp_path / "run",
    })
    with pytest.raises(ValueError, match="Model cannot be built"):
        batch.run()
    assert jobs == [] and not (tmp_path / "run" / "progress.json").exists()
    assert (tmp_path / "run" / "preflight_failure.json").exists()


def test_a_hook_default_is_required_when_no_hook_model_is_selected(aws, tmp_path):
    text = MODEL_CONFIG.replace('[role_defaults.hook]\nmodel = "global.amazon.nova-2-lite-v1:0"\nalias = "standard"\n', "")
    with pytest.raises(ProviderConfigurationError, match="role 'hook'"):
        create_evaluator(tmp_path, roles=("agent",), config_text=text)


@pytest.mark.parametrize("options", [
    {"roles": ()}, {"roles": ("same", "same")}, {"roles": ("agent", "")},
    {"roles": ("judge",)}, {"roles": ("agent", "agent")},
    {"models": {"unknown": "nova"}}, {"models": {"agent": "missing"}},
    {"models": {"judge": "missing"}},
])
def test_invalid_selection_rejected(aws, tmp_path, options):
    with pytest.raises((ValueError, ProviderConfigurationError)):
        create_evaluator(tmp_path, **options)


def test_identity_comes_only_from_the_table_key(aws, tmp_path):
    text = MODEL_CONFIG.replace("max_tokens = 1\n", 'max_tokens = 1\nmodel_id = "other"\n', 1)
    with pytest.raises(ProviderConfigurationError, match="gets its identity"):
        create_evaluator(tmp_path, roles=("agent",), config_text=text)
