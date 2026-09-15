"""Offline lifecycle, scoring, and real agent-tool boundary checks."""

import asyncio
import json

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import ToolException

from benchmark.integrations.smart_dispute import load_cases
from benchmark.integrations.smart_dispute.evaluator import SmartDisputeEvaluator
from benchmark.integrations.smart_dispute.provider import SmartDisputeBenchmark
from benchmark.integrations.smart_dispute.scoring import score_case
from evaluator import AgentFlow, AgentReport, AgentRequest, BaselineDeepAgent, BenchmarkResult
from evaluator.tools import ToolCallRecord, ToolSession, TrajectoryMessage
from tests.evaluator.model_helpers import ScriptedModel
from tests.executor.runtime_helpers import create_workspace, node


@pytest.fixture(scope="module")
def cases():
    return load_cases()


def test_conversation_is_private_bounded_and_fresh_per_trial(cases):
    case = cases[0]
    simulator = ScriptedModel(responses=[AIMessage(content="The card ends in 4407.")])
    benchmark = SmartDisputeBenchmark((case,), simulator, num_trials=2, max_ask_customer=1)
    trials = list(benchmark.cases())
    first, second = [benchmark.prepare_case(trial) for trial in trials]
    first.open()
    second.open()
    assert not simulator._contexts
    assert [benchmark.native_ids(trial)["trial"] for trial in trials] == [0, 1]
    request = AgentRequest(execution_id="private", task_id=benchmark.task_id(trials[0]),
                           text=first.text, documents=first.documents, conversation=first.conversation)
    visible = json.dumps(request.messages())
    assert request.task_id == "0" and not request.documents
    assert case.case_id not in visible and "customer_facts" not in visible
    assert case.simulation["customer_facts"][-1] not in visible
    assert first.ask_customer("What are the last four digits of your card?") == "The card ends in 4407."
    assert [message.role for message in first.conversation()] == ["user", "assistant", "user"]
    assert len(second.conversation()) == 1 and second.customer_turns == 0
    assert case.simulation["customer_facts"][-1] in simulator._contexts[0][0].text
    assert case.expected["terminal_outcome"] not in simulator._contexts[0][0].text
    with pytest.raises(ToolException, match="limit"):
        first.ask_customer("One more question.")
    assert len(simulator._contexts) == 1
    result = first.evaluate(AgentReport(execution_id="private", status="completed"))
    assert result.score == 0 and result.terminal_reason == "customer_turn_limit"
    assert not result.score_components["native_evaluation_complete"]
    first.close()
    with pytest.raises(ValueError, match="closed"):
        first.ask_customer("Late message.")
    assert not second.session.closed
    second.close()


@pytest.mark.parametrize("failure", ["empty", "whitespace", "exception"])
def test_simulator_failure_preserves_delivered_dialogue(cases, monkeypatch, failure):
    simulator = ScriptedModel(responses=[AIMessage(content=" " if failure == "whitespace" else "")])
    if failure == "exception":
        def fail(*args, **kwargs):
            raise OSError("Simulator unavailable.")
        monkeypatch.setattr(ScriptedModel, "invoke", fail)
    benchmark = SmartDisputeBenchmark((cases[0],), simulator)
    case = next(iter(benchmark.cases()))
    prepared = benchmark.prepare_case(case)
    prepared.open()
    report = AgentReport(execution_id="simulator", status="completed", history=({"type": "ai", "content": "Done."},))
    result = prepared.evaluate(report)
    assert result.score == 0 and result.score_components["native_evaluation_complete"]
    with pytest.raises(RuntimeError, match="simulator failed"):
        prepared.ask_customer("Please confirm the merchant.")
    with pytest.raises(RuntimeError, match="execution failed"):
        prepared.evaluate(report)
    result = benchmark.finalize_result(case, prepared, BenchmarkResult(execution_id=report.execution_id, score=0, terminal_reason="agent_error"))
    assert not result.score_components["native_evaluation_complete"]
    assert result.diagnostics["simulator_error"] in {"ValueError", "OSError"}
    assert prepared.conversation()[-1].content == "Please confirm the merchant."
    prepared.close()


@pytest.mark.parametrize("architecture", ["baseline", "agentflow"])
@pytest.mark.parametrize("forbidden", [None, "create_dispute_claim", "send_secure_upload_link"])
def test_real_agents_score_success_and_rejected_forbidden_attempts(cases, tmp_path, architecture, forbidden):
    operations = [
        ("ask_customer", {"message": "Please confirm the transaction."}),
        ("get_customer_context", {}),
        ("check_merchant_credits", {}),
        ("search_transactions", {}),
        ("check_dispute_eligibility", {"transaction_id": "txn_001_1"}),
        ("complete_smart_dispute_writeoff", {"transaction_id": "txn_001_1"}),
    ]
    if forbidden:
        operations.insert(0, (forbidden, {}))
    responses = [AIMessage(content="", tool_calls=[{
        "name": name, "args": arguments, "id": f"call_{index}", "type": "tool_call",
    }]) for index, (name, arguments) in enumerate(operations)]
    if architecture == "agentflow":
        _, package = create_workspace(tmp_path, nodes={"check": node("process")}, entries=["check"])
        responses.append(AIMessage(content="", tool_calls=[{
            "name": "ProcessResult", "args": {"summary": "Completed."}, "id": "result", "type": "tool_call",
        }]))
        agent = AgentFlow(package, model=ScriptedModel(responses=responses),
                          workspace_store_root=tmp_path / "runs", profile_key="aws")
    else:
        responses.append(AIMessage(content="Completed."))
        agent = BaselineDeepAgent(ScriptedModel(responses=responses), system_prompt="Resolve the card dispute.", max_steps=200)
    simulator = ScriptedModel(responses=[AIMessage(content="Yes, that is the transaction.")])
    benchmark = SmartDisputeBenchmark((cases[0],), simulator)
    run = asyncio.run(benchmark.evaluate(agent))
    result, report = run.benchmark_results[0], run.agent_reports[0]
    assert report.status == "completed", report.diagnostics
    assert result.score_components["native_evaluation_complete"], result.diagnostics
    assert result.score == float(forbidden is None)
    assert result.score_components["procedure_correct"]
    assert result.score_components["terminal_outcome_correct"]
    assert result.diagnostics["forbidden_attempts"] == ([forbidden] if forbidden else [])
    assert result.native_ids["source_case_id"] == cases[0].case_id
    assert result.diagnostics["customer_turns"] == 1
    if forbidden:
        recorded = [call["name"] for message in result.diagnostics["trajectory"] for call in message["tool_calls"]]
        assert forbidden not in recorded
        assert forbidden in [call["name"] for call in result.diagnostics["reported_tool_calls"]]


def test_dependency_order_failed_calls_and_outcome_are_independent(cases):
    from benchmark.integrations.smart_dispute import DisputeTools

    backend = DisputeTools(cases[0].backend)
    session = ToolSession({"assistant": backend.tools()})
    report = AgentReport(execution_id="order", status="completed", history=({"type": "ai", "content": "Done."},))
    operations = [
        ("check_merchant_credits", {}),
        ("get_customer_context", {}),
        ("search_transactions", {}),
        ("check_dispute_eligibility", {"transaction_id": "txn_001_1"}),
        ("complete_smart_dispute_writeoff", {"transaction_id": "txn_001_1"}),
    ]
    for index, (name, arguments) in enumerate(operations):
        session.process_turn(TrajectoryMessage(role="assistant", tool_calls=(
            ToolCallRecord(id=str(index), name=name, arguments=arguments, requestor="assistant"),
        )))
    result = score_case(report, cases[0].expected, session.trajectory, backend.business_outcome())
    assert result.score == 0 and result.score_components["unordered_reward"] == 1
    assert result.score_components["dependency_coverage"] == 0.8
    session.wrap_tool("assistant", "check_merchant_credits").func()
    assert score_case(report, cases[0].expected, session.trajectory, backend.business_outcome()).score == 1
    assert score_case(report, cases[0].expected, session.trajectory, "incorrect").score == 0
    # A failed repeated write-off must not change the set of successful events.
    session.wrap_tool("assistant", "complete_smart_dispute_writeoff").func(transaction_id="txn_001_1")
    result = score_case(report, cases[0].expected, session.trajectory, backend.business_outcome())
    assert result.diagnostics["successful_events"].count("complete_smart_dispute_writeoff") == 1
    session.close()


def test_default_selection_and_invalid_source_index():
    group = SmartDisputeEvaluator({"benchmark": "smart_dispute"}).prepare()["cce0001"]
    assert len(group.factories) == len(group.task_ids) == 50
    with pytest.raises(ValueError, match="original source"):
        SmartDisputeEvaluator({"task_indices": [50]}).prepare()
