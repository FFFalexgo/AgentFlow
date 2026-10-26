"""Tau2 selections, policy delivery, and role wiring with provider-free models."""

import ast
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from benchmark.integrations.tau2.evaluator import SOURCE_ROOT, Tau2Evaluator, Tau2EvaluatorConfig, load_baseline_prompt
from benchmark.integrations.tau2.provider import Tau2Config
from evaluator import AgentReport
from evaluator import evaluator as runtime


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
    class Model:
        def __init__(self, role):
            self.role, self.calls = role, 0

        def bind_tools(self, tools, **kwargs):
            return self

        def invoke(self, messages):
            self.calls += 1
            if self.role == "judge":
                return AIMessage(content=json.dumps({"results": [{"expectedOutcome": "The agent said Hello.", "reasoning": "Offline probe", "metExpectation": True}]}))
            return AIMessage(content="Customer reply")

    models = {role: Model(role) for role in ("agent", "simulator", "judge")}
    service = SimpleNamespace(model_ids={role: "offline" for role in models}, provenance={}, open=lambda: nullcontext(models))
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
    batch = Tau2Evaluator({"domains": [domain], "split": "base", "agents": ["baseline"], "workers": 1, "output_dir": tmp_path, **selection})
    policy_root = batch.config.dataset_root / "domains" / domain
    policies = [(policy_root / name).read_text(encoding="utf-8") for name in policy_files]

    class Agent:
        def __init__(self, model, *, system_prompt, max_steps):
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
    assert models["simulator"].calls == 2 * len(expected)
    assert models["judge"].calls == int(needs_judge)
    assert (tmp_path / "judge_probe.json").exists() is needs_judge


@pytest.mark.parametrize("settings", [
    {"domains": []}, {"domains": ["retail", "retail"]},
    {"domains": ["retail", "telecom"], "task_ids": ["0"]},
])
def test_invalid_domain_selection(settings):
    with pytest.raises(ValueError):
        Tau2EvaluatorConfig.model_validate(settings)


def test_source_index_must_belong_to_split():
    batch = Tau2Evaluator({"domains": ["retail"], "split": "test", "task_indices": [0]})
    with pytest.raises(ValueError, match="Source indices must belong to the selected split"):
        batch.prepare()
