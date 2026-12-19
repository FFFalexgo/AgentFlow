"""Native text reward rules exercised without domain objects or network calls."""

import json

import pytest
from evaluator import AgentReport
from langchain_core.messages import AIMessage

from ..dataset import Tau2Task
from evaluator.tools import ToolCallRecord, TrajectoryMessage
from ..scoring import action_matches, score_task
from provider import ModelHandle, ModelMetadata, ModelProvider, ModelSelection, ProviderSession, ProviderInvocationError
from tests.evaluator.model_helpers import ScriptedModel
from tests.session_helpers import model_session


def score(criteria, *, trajectory=(), termination="agent_stop", assertions=(), provider_session=None, judge_selection=None, **dbs):
    task = Tau2Task(id="fixture", domain="retail", instructions="", index=7, raw={"evaluation_criteria": criteria})
    values = dict(actual_agent_db="actual", reference_agent_db="reference", actual_user_db=None, reference_user_db=None)
    values.update(dbs)
    return score_task(task, AgentReport(execution_id="exec_fixture", status="completed"), trajectory, assertion_results=assertions, tool_types={}, termination=termination, provider_session=provider_session, judge_selection=judge_selection, **values)


@pytest.mark.parametrize("basis,expected", [("DB", 0), ("ENV_ASSERTION", 1), ("ACTION", 1), ("COMMUNICATE", 1), ("NL_ASSERTION", 1)])
def test_selected_basis_only(basis, expected):
    result = score({"reward_basis": [basis], "actions": [], "nl_assertions": []})
    assert result.score == expected
    assert result.score_components["native_evaluation_complete"]


@pytest.mark.parametrize("criteria,termination,expected", [(None,"max_steps",0), ({},"user_stop",1), ({"actions":[]},"agent_stop",0), ({"reward_basis":[]},"agent_stop",1)])
def test_null_empty_and_termination(criteria, termination, expected):
    assert score(criteria, termination=termination).score == expected


def test_combined_environment_and_assertion_count():
    criteria = {"reward_basis": ["DB", "ENV_ASSERTION"], "actions": [], "env_assertions": [{}]}
    assert score(criteria, assertions=(True,), actual_agent_db="reference").score == 1
    assert score(criteria, assertions=(False,), actual_agent_db="reference").score == 0
    failed = score(criteria, assertions=())
    assert not failed.score_components["native_evaluation_complete"]
    assert failed.terminal_reason == "evaluation_error"


def test_action_source_subset_and_repeated_matches():
    call = ToolCallRecord(id="1", name="change", arguments={"a": 1}, requestor="user")
    action = {"name": "change", "arguments": {"a": 1, "b": 2}, "requestor": "assistant"}
    assert action_matches(action, call)
    assert action_matches({**action, "compare_args": []}, call)
    assert not action_matches({**action, "compare_args": ["b"]}, call)
    assert action_matches(action, call.model_copy(update={"arguments": {}}))
    trajectory = (TrajectoryMessage(role="user", tool_calls=(call,)), TrajectoryMessage(role="tool", id="1", requestor="user", content="done"))
    result = score({"actions": [action, action], "reward_basis": ["ACTION"]}, trajectory=trajectory)
    assert result.score == 1


@pytest.mark.parametrize("role,expected", [("assistant",1), ("user",0), ("tool",0)])
def test_only_delivered_assistant_text_counts(role, expected):
    if role == "tool":
        call = ToolCallRecord(id="1", name="read", arguments={}, requestor="assistant")
        trajectory = (TrajectoryMessage(role="assistant", tool_calls=(call,)), TrajectoryMessage(role="tool", id="1", requestor="assistant", content="USD 1,000"))
    else:
        trajectory = (TrajectoryMessage(role=role, content="USD 1,000"),)
    assert score({"reward_basis":["COMMUNICATE"], "communicate_info":["usd 1000"]}, trajectory=trajectory).score == expected


@pytest.mark.parametrize("response", [
    '{}', '{"results":[]}',
    '{"results":[{"expectedOutcome":"secret","reasoning":"yes","metExpectation":"true"}]}',
    'not json', RuntimeError("secret provider response"),
])
def test_judge_failure_is_incomplete_with_partial_components(response, monkeypatch):
    if isinstance(response, Exception):
        def fail(model, messages, **kwargs):
            raise response
        monkeypatch.setattr(ScriptedModel, "_generate", fail)
    judge = ScriptedModel(responses=[AIMessage(content=response if isinstance(response, str) else "")])

    with model_session(monkeypatch, models={"others": judge}) as session:
        result = score(
            {"reward_basis":["NL_ASSERTION"], "nl_assertions":["secret"]},
            provider_session=session, judge_selection=ModelSelection("others", "default"),
        )
    assert result.score == 0
    assert result.score_components["communicate_reward"] == 1
    assert not result.score_components["native_evaluation_complete"]
    assert "secret" not in result.model_dump_json()


def test_judge_duplicates_and_missing_judge(monkeypatch):
    criteria = {"reward_basis":["NL_ASSERTION"], "nl_assertions":["same", "same"]}
    payload = {"results":[dict(expectedOutcome="same", reasoning="okay", metExpectation=True)]*2}
    model = ScriptedModel(responses=[AIMessage(content=json.dumps(payload))])
    with model_session(monkeypatch, models={"others": model}) as session:
        assert score(criteria, provider_session=session, judge_selection=ModelSelection("others", "default")).score == 1
        assert not score(criteria, provider_session=session).score_components["native_evaluation_complete"]


@pytest.mark.parametrize("criteria,termination,expected", [(None,"agent_stop",1), ({"actions":[]},"max_steps",0)])
def test_native_shortcuts_precede_transcript_validation(criteria, termination, expected):
    pending = ToolCallRecord(id="pending", name="tool", arguments={}, requestor="assistant")
    result = score(criteria, termination=termination, trajectory=(TrajectoryMessage(role="assistant", tool_calls=(pending,)),))
    assert result.score == expected
    assert result.score_components["native_evaluation_complete"]


@pytest.mark.parametrize("response", ["valid", "invalid", "provider_failure"])
def test_session_judge_retains_native_scores_attribution_and_failure_usage(
    tmp_path, monkeypatch, response,
):
    config = tmp_path / "models.toml"
    config.write_text("""
[models.judge]
provider = "sagemaker"
[models.judge.aliases.default]
""", encoding="utf-8")
    provider = ModelProvider(config)
    content = json.dumps({"results": [{
        "expectedOutcome": "same", "reasoning": "Observed.", "metExpectation": True,
    }]}) if response == "valid" else "not JSON"
    model = ScriptedModel(responses=[AIMessage(
        content=content, response_metadata={"model_usage": {"input_tokens": 3, "output_tokens": 1}},
    )])

    def build(session, alias, spec):
        session._stack.callback(model.close)
        return ModelHandle(model, ModelMetadata(alias=alias, model_id=spec.model_id, provider=spec.provider, parameters=spec.parameters, region=None))

    monkeypatch.setattr(ProviderSession, "_build", build)
    if response == "provider_failure":
        def fail(model, messages, **kwargs):
            raise ProviderInvocationError("Unavailable.", usage={"input_tokens": 3})
        monkeypatch.setattr(ScriptedModel, "_generate", fail)
    resolutions = []
    with provider.open() as session:
        resolve = session.resolve

        def record(selection, *, scope):
            resolutions.append((selection, scope))
            return resolve(selection, scope=scope)

        monkeypatch.setattr(session, "resolve", record)
        result = score(
            {"reward_basis": ["NL_ASSERTION"], "nl_assertions": ["same"]},
            provider_session=session, judge_selection=ModelSelection("judge", "default"),
        )
        assert result.score == (1 if response == "valid" else 0)
        assert result.score_components["native_evaluation_complete"] is (response == "valid")
        assert result.diagnostics["judge"]["agent_record"]["model_id"] == "judge"
        assert result.diagnostics["judge"]["usage"]["input_tokens"] == 3
        assert resolutions == [(ModelSelection("judge", "default"), "exec_fixture/judge")]
        assert model._closed == 0
    assert model._closed == 1
