"""Tau2 selections, policy delivery, and role wiring with provider-free models."""

import ast
import json
from contextlib import nullcontext

import pytest
from langchain_core.messages import AIMessage

from benchmark.integrations.tau2.evaluator import SOURCE_ROOT, Tau2Evaluator, Tau2EvaluatorConfig, load_baseline_prompt
from benchmark.integrations.tau2.provider import Tau2Config
from evaluator import AgentReport
from evaluator import evaluator as runtime
from provider import ModelHandle, ModelMetadata, ModelProvider, ProviderSession
from tests.evaluator.provider_helpers import role_provider
from tests.evaluator.model_helpers import ScriptedModel


@pytest.mark.parametrize("domain", ["retail", "telecom"])
def test_baseline_prompt_matches_native_tau2(domain):
    source_path = SOURCE_ROOT / "tau2/agent/llm_agent.py"
    if not source_path.is_file():
        pytest.skip("Prompt parity requires the optional full upstream tau2 checkout.")
    source = ast.parse(source_path.read_text(encoding="utf-8"))
    native = {
        node.targets[0].id: ast.literal_eval(node.value.func.value).strip()
        for node in source.body
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name)
        and node.targets[0].id in {"AGENT_INSTRUCTION", "SYSTEM_PROMPT"}
    }
    config = Tau2Config(domain=domain)
    folder = Tau2EvaluatorConfig().dataset_root / "domains" / domain
    if domain == "retail":
        policy = (folder / "policy.md").read_text(encoding="utf-8")
    else:
        main = (folder / "main_policy.md").read_text(encoding="utf-8")
        support = (folder / "tech_support_manual.md").read_text(encoding="utf-8")
        policy = f"<main_policy>\n{main}\n</main_policy>\n<tech_support_policy>\n{support}\n</tech_support_policy>"
    assert load_baseline_prompt(config) == native["SYSTEM_PROMPT"].format(
        agent_instruction=native["AGENT_INSTRUCTION"], domain_policy=policy,
    )


@pytest.fixture
def models(monkeypatch):
    """Supply scripted role models at the shared model-service boundary."""
    models = {
        role: ScriptedModel(responses=[AIMessage(content=(
            json.dumps({"results": [{
                "expectedOutcome": "The agent said Hello.", "reasoning": "Offline probe", "metExpectation": True,
            }]}) if role == "judge" else "Customer reply"
        ))])
        for role in ("agent", "simulator", "judge")
    }
    service = role_provider(lambda: nullcontext(models))
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: service)
    return models


@pytest.mark.parametrize("domain, selection, expected, policy_files, needs_judge", [
    ("retail", {"task_ids": ["2", "0"]}, [("2", 2), ("0", 0)], ("policy.md",), True),
    ("telecom", {"task_indices": [11, 8]}, [
        ("[mobile_data_issue]airplane_mode_on|data_mode_off[PERSONA:None]", 11),
        ("[mobile_data_issue]airplane_mode_on|user_abroad_roaming_enabled_off[PERSONA:None]", 8),
    ], ("main_policy.md", "tech_support_manual.md"), False),
])
def test_selected_tasks_deliver_policy_and_use_native_roles(monkeypatch, tmp_path, models, domain, selection, expected, policy_files, needs_judge):
    batch = Tau2Evaluator({"domain": domain, "split": "base", "agents": ["baseline"], "workers": 1, "output_dir": tmp_path, **selection})
    policy_root = batch.config.dataset_root / "domains" / domain
    policies = [(policy_root / name).read_text(encoding="utf-8") for name in policy_files]

    class Agent:
        def __init__(self, *, system_prompt, max_steps, provider_session):
            model = provider_session.resolve(provider_session.default("agent"), scope="test/baseline").model
            assert model is models["agent"]
            assert all(policy in system_prompt for policy in policies)

        async def run(self, request, tools):
            assert request.text.startswith(f"Help the customer with their {domain}")
            assert all(policy not in request.text for policy in policies)
            assert request.messages()[-1] == {"role": "user", "content": "Customer reply"}
            exposed = {tool.name: tool for tool in tools}
            assert exposed["ask_customer"].func("Clarify please") == "Customer reply"
            return AgentReport(execution_id=request.execution_id, status="blocked")

    monkeypatch.setattr(runtime, "BaselineDeepAgent", Agent)
    summary = batch.run()
    assert [(row["native_ids"]["task_id"], row["native_ids"]["index"]) for row in summary] == expected
    assert all(row["status"] == "blocked" and row["score_components"]["native_evaluation_complete"] for row in summary)
    assert len(models["simulator"]._contexts) == 2 * len(expected)
    assert len(models["judge"]._contexts) == int(needs_judge)
    assert (tmp_path / "judge_probe.json").exists() is needs_judge


@pytest.mark.parametrize("settings", [{"domain": "airline"}, {"domains": ["retail"]}])
def test_invalid_domain_selection(settings):
    with pytest.raises(ValueError):
        Tau2EvaluatorConfig.model_validate(settings)


def test_source_index_must_belong_to_split():
    batch = Tau2Evaluator({"domain": "retail", "split": "test", "task_indices": [0]})
    with pytest.raises(ValueError, match="Source indices must belong to the selected split"):
        batch.prepare()


@pytest.mark.parametrize("invalid_probe", [False, True])
def test_session_roles_keep_attribution_and_lifetime_through_scoring(
    tmp_path, monkeypatch, invalid_probe,
):
    from dataclasses import replace
    from benchmark.integrations.tau2 import evaluator as integration, provider as native

    task = integration.load_tasks("retail", task_ids=("2",))[0]
    task = replace(task, raw={**task.raw, "evaluation_criteria": {
        "reward_basis": ["NL_ASSERTION"], "nl_assertions": ["The agent said Hello."],
    }})
    monkeypatch.setattr(integration, "load_tasks", lambda *args, **kwargs: [task])
    monkeypatch.setattr(native, "load_tasks", lambda *args, **kwargs: [task])
    config = tmp_path / "models.toml"
    config.write_text("""
[models.agent]
provider = "bedrock"
[models.agent.aliases.default]
[models.customer]
provider = "sagemaker"
temperature = 0.2
[models.customer.aliases.default]
[models.judge]
provider = "openrouter"
reasoning_effort = "low"
[models.judge.aliases.default]
[role_defaults.agent]
model = "agent"
alias = "default"
[role_defaults.hook]
model = "agent"
alias = "default"
[role_defaults.others]
model = "customer"
alias = "default"
""", encoding="utf-8")
    service = ModelProvider(config)
    built, resolutions = [], []
    resolve = ProviderSession.resolve

    def record(session, selection, *, scope):
        resolutions.append((selection, scope))
        return resolve(session, selection, scope=scope)

    def build(session, alias, spec):
        reply = AIMessage(
            content=("not JSON" if invalid_probe else json.dumps({"results": [{
                "expectedOutcome": "The agent said Hello.", "reasoning": "Observed.", "metExpectation": True,
            }]})) if spec.model_id == "judge" else "Customer reply",
            response_metadata={"model_usage": {"input_tokens": 2, "output_tokens": 1}},
        )
        model = ScriptedModel(responses=[reply])
        built.append((spec.model_id, model))
        session._stack.callback(model.close)
        return ModelHandle(model, ModelMetadata(alias=alias, model_id=spec.model_id, provider=spec.provider, parameters=spec.parameters, region=None))

    monkeypatch.setattr(ProviderSession, "resolve", record)
    monkeypatch.setattr(ProviderSession, "_build", build)
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: service)
    finalize = native.Tau2Benchmark.finalize_result

    def finalizer(benchmark, case, prepared, result):
        # The first five models belong to the already-closed check and preflight sessions.
        assert all(model._closed == 0 for _, model in built[5:])
        assert result.score == 1
        return finalize(benchmark, case, prepared, result)

    monkeypatch.setattr(native.Tau2Benchmark, "finalize_result", finalizer)

    class Agent:
        def __init__(self, **kwargs):
            pass

        async def run(self, request, tools):
            assert next(tool for tool in tools if tool.name == "ask_customer").func("Hello") == "Customer reply"
            return AgentReport(execution_id=request.execution_id, status="completed", output="Hello")

    monkeypatch.setattr(runtime, "BaselineDeepAgent", Agent)
    batch = Tau2Evaluator({
        "provider_config": config,
        "domain": "retail", "agents": ["baseline"], "workers": 1,
        "models": {"judge": {"model": "judge", "alias": "default"}}, "output_dir": tmp_path / "output",
    })
    if invalid_probe:
        with pytest.raises(ValueError):
            batch.run()
        assert not (batch.output_dir / "progress.json").exists()
    else:
        rows = batch.run()
        assert len(rows) == 1 and all(row["score"] == 1 for row in rows)
        for row in rows:
            diagnostic = row["diagnostics"]["evaluation"]
            assert diagnostic["simulator"]["agent_record"]["model_id"] == "customer"
            assert diagnostic["simulator"]["agent_record"]["provider"] == "sagemaker"
            assert diagnostic["simulator"]["usage"]["input_tokens"] == 4
            assert diagnostic["judge"]["agent_record"]["model_id"] == "judge"
            assert diagnostic["judge"]["agent_record"]["provider"] == "openrouter"
            assert diagnostic["judge"]["usage"]["input_tokens"] == 2
        simulator_scopes = [scope for selection, scope in resolutions if scope.startswith("tau2/")]
        assert simulator_scopes == ["tau2/retail/2/simulator"]
        assert len([scope for _, scope in resolutions if scope.endswith("/judge")]) == 3
        assert len([model for name, model in built if name == "customer"]) == 2
    probe = json.loads((batch.output_dir / "judge_probe.json").read_text())
    assert probe["valid_response"] is not invalid_probe
    assert probe["agent_record"]["model_id"] == "judge"
    assert probe["usage"]["input_tokens"] == 2
    assert all(model._closed == 1 for _, model in built)
