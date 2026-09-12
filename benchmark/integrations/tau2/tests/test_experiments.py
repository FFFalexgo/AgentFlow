"""Offline native experiments using evaluator services and scripted model calls."""

import json
from pathlib import Path
from threading import Barrier, get_ident

import pytest
from langchain_core.messages import AIMessage

from benchmark import experiments
from benchmark.integrations.tau2 import experiments as tau2_experiments
from benchmark.integrations.tau2.provider import Tau2Config
from evaluator import AgentReport, ModelProvider, PolicyGraph


@pytest.fixture
def provider(monkeypatch):
    """Use real evaluator client ownership with scripted Codex model boundaries."""
    import codex_provider

    models = []

    class Model:
        def __init__(self, *, model, reasoning_effort):
            self.model_id = model
            self.owner, self.closed = get_ident(), False
            self.calls = 0
            models.append(self)

        def bind_tools(self, tools, **kwargs):
            return self

        def invoke(self, messages):
            assert get_ident() == self.owner and not self.closed
            self.calls += 1
            if self.model_id == "judge":
                return AIMessage(content=json.dumps({"results": [{"expectedOutcome": "The agent said Hello.", "reasoning": "Offline probe", "metExpectation": True}]}))
            return AIMessage(content="Customer reply")

        def close(self):
            assert get_ident() == self.owner and not self.closed
            self.closed = True

    monkeypatch.setattr(codex_provider, "CodexAppServerChatModel", Model)
    return ModelProvider("codex", model_ids={role: role for role in ("agent", "simulator", "judge")}), models


@pytest.mark.parametrize("mode", ["full", "latest"])
def test_experiments_preserve_order_trials_graphs_and_private_clients(monkeypatch, tmp_path, provider, mode):
    """Run a small concurrent batch with both recorded outcomes and failed trials."""
    service, models = provider
    agents = []
    barrier = Barrier(2, timeout=20)
    selected = {
        "retail": ("2", "0"),
        "telecom": (
            "[mobile_data_issue]airplane_mode_on|data_mode_off[PERSONA:None]",
            "[mobile_data_issue]airplane_mode_on|user_abroad_roaming_enabled_off[PERSONA:None]",
        ),
    }
    failing_tasks = {"2", selected["telecom"][1]}

    class Agent:
        def __init__(self, *args, model=None, **kwargs):
            if model is not None:
                assert isinstance(args[0], PolicyGraph)
                assert kwargs["conversation_mode"] == mode
                assert "system_prompt" not in kwargs
            else:
                assert "conversation_mode" not in kwargs
                assert kwargs["system_prompt"] in prompts.values()
            self.model = model or args[0]
            self.calls = 0
            agents.append(self)
            barrier.wait()

        async def run(self, request, tools):
            assert request.text.startswith("Help the customer with their ") and len(request.text) < 200
            assert all(prompt not in request.text for prompt in prompts.values())
            messages = request.messages()
            assert messages[-1] == {"role": "user", "content": "Customer reply"}
            assert len(messages) == 3
            self.model.invoke(messages)
            exposed = {tool.name: tool for tool in tools}
            assert exposed["ask_customer"].func("Clarify please") == "Customer reply"
            self.calls += 1
            if self.calls == 2 and request.task_id in failing_tasks:
                raise RuntimeError("Private fixture failure")
            return AgentReport(execution_id=request.execution_id, status="blocked", output=request.execution_id)

    monkeypatch.setattr(experiments, "AgentFlow", Agent)
    monkeypatch.setattr(experiments, "BaselineDeepAgent", Agent)
    output = tmp_path / "run"
    configs = [Tau2Config(domain=domain, task_ids=ids, task_split="base", num_trials=2) for domain, ids in selected.items()]
    root = Path(__file__).resolve().parents[4]
    graphs = {
        config.domain: PolicyGraph.load(root / "benchmark/graph/tau2" / config.domain / "package")
        for config in configs
    }
    groups, provenance = tau2_experiments.prepare(configs, service, output)
    prompts = {config.domain: tau2_experiments.load_baseline_prompt(config) for config in configs}
    assert len(set(prompts.values())) == 2 and all(len(prompt) > 200 for prompt in prompts.values())
    summary = experiments.run(groups, service, output, graphs=graphs, agents=("agentflow", "baseline"), workers=2, baseline_prompt=prompts, provenance=provenance, conversation_mode=mode)
    assert not (output / "packages").exists()
    expected = [(agent, domain, task_id, trial) for agent in ("agentflow", "baseline") for domain, ids in selected.items() for task_id in ids for trial in range(2)]
    assert [(row["agent"], row["domain"], row["native_ids"]["task_id"], row["trial"]) for row in summary] == expected
    assert json.loads(json.dumps(summary)) == json.loads((output / "summary.json").read_text(encoding="utf-8"))
    for row in summary:
        path = Path(row["result"])
        record = json.loads(path.read_text(encoding="utf-8"))
        failed = row["trial"] == 1 and row["native_ids"]["task_id"] in failing_tasks
        assert record["status"] == ("failed" if failed else "blocked")
        assert record["score_components"]["native_evaluation_complete"] is not failed
        assert record["provider"] == "codex" and record["workers"] == 2
        assert record["models"] == service.model_ids
        assert record["conversation_mode"] == (mode if row["agent"] == "agentflow" else None)
        assert record["baseline_prompt"] == (prompts[row["domain"]] if row["agent"] == "baseline" else None)
    assert len(agents) == len({id(agent.model) for agent in agents})
    assert all(model.closed for model in models)
    assert sum(model.calls for model in models if model.model_id == "judge") == 1


def test_single_task_baseline_needs_no_graph_or_judge_probe(monkeypatch, tmp_path, provider):
    service, models = provider

    class Agent:
        def __init__(self, model, **kwargs):
            pass

        async def run(self, request, tools):
            return AgentReport(execution_id=request.execution_id, status="completed")

    monkeypatch.setattr(experiments, "BaselineDeepAgent", Agent)
    config = Tau2Config(domain="retail", task_ids=("1",), task_split="base")
    output = tmp_path / "single"
    groups, provenance = tau2_experiments.prepare([config], service, output)
    summary = experiments.run(groups, service, output, agents=("baseline",), provenance=provenance)
    assert len(summary) == 1 and summary[0]["native_ids"] == {"task_id": "1", "index": 1, "trial": 0}
    assert summary[0]["score"] == 0 and summary[0]["score_components"]["native_evaluation_complete"]
    assert not (output / "packages").exists() and not (output / "judge_probe.json").exists()
    assert all(model.closed for model in models)
    with pytest.raises(FileExistsError):
        tau2_experiments.prepare([config], service, output)


@pytest.mark.parametrize("configs", [[], [Tau2Config(domain="retail"), Tau2Config(domain="retail")]])
def test_invalid_selections_stop_before_clients_or_writes(tmp_path, provider, configs):
    service, models = provider
    output = tmp_path / "invalid"
    with pytest.raises(ValueError):
        tau2_experiments.prepare(configs, service, output)
    assert not output.exists() and not models


@pytest.mark.parametrize("roles", [{"agent": "agent"}, {"agent": "agent", "simulator": "simulator"}])
def test_missing_native_model_roles_stop_before_calls(tmp_path, provider, roles):
    _, models = provider
    service = ModelProvider("codex", roles=tuple(roles), model_ids=roles)
    with pytest.raises(ValueError, match="requires agent and simulator|require a judge"):
        tau2_experiments.prepare([Tau2Config(domain="retail", task_ids=("2",))], service, tmp_path)
    assert not models and not list(tmp_path.iterdir())
