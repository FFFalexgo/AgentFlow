"""Offline lifecycle, scoring, and policy-package checks."""

import json
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from langchain_core.tools import ToolException
from pydantic import ValidationError

from benchmark.integrations.smart_dispute import load_cases
from benchmark.integrations.smart_dispute.evaluator import SmartDisputeEvaluator
from benchmark.integrations.smart_dispute.provider import (
    PACKAGE_TOOL_NAMES,
    SmartDisputeBenchmark,
)
from benchmark.integrations.smart_dispute.scoring import score_case
from evaluator import AgentReport, AgentRequest, BenchmarkResult
from evaluator.tools import ToolCallRecord, ToolSession, TrajectoryMessage
from executor.graph import PolicyGraph
from executor.hook import HookResult, NodeHook, load_hook_class
from executor.request import RunRequest
from executor.utils import json_schema_to_pydantic_type
from executor.workspace import ExecutionWorkspace
from tests.evaluator.model_helpers import ScriptedModel

PACKAGE_ROOT = (
    Path(__file__).resolve().parents[3]
    / "graph"
    / "smart_dispute"
    / "cce0001"
    / "package"
)
CUSTOMER_CONTEXT_RESULT = {
    "caller_type": "primary",
    "caller_authenticated": True,
    "jurisdiction": "Canadian Consumer",
    "card_network": "Mastercard",
    "card_product": "Credit",
    "card_last_four": "4407",
    "processing_system": "TSYS",
}


@pytest.fixture(scope="module")
def cases():
    return load_cases()


@pytest.fixture
def policy_workspace(tmp_path: Path) -> ExecutionWorkspace:
    return ExecutionWorkspace.initialize(
        graph=PolicyGraph.load(PACKAGE_ROOT),
        request=RunRequest(text="Resolve the dispute.", documents=()),
        workspace_store_root=tmp_path,
        copy_graph_files=True,
    )


def _run_persistence_hook(
    workspace: ExecutionWorkspace,
    node_id: str,
    structured_result: dict,
) -> HookResult:
    hook_class = load_hook_class(
        workspace.source_root,
        "hooks/memory.py:PersistDisputeResults",
        expected_base=NodeHook,
    )
    hook = hook_class(
        phase="post_node",
        workspace=workspace,
        attempt=1,
        node_id=node_id,
        node_attempt=1,
        node_result={"structured_result": structured_result},
    )
    return HookResult.model_validate(hook.attempt())


def test_policy_package_scopes_every_business_tool() -> None:
    graph_document = json.loads(
        (PACKAGE_ROOT / "graph.json").read_text(encoding="utf-8")
    )
    overlay = json.loads(
        (PACKAGE_ROOT / "overlay.json").read_text(encoding="utf-8")
    )
    configured_names = {
        reference.rpartition(":")[2]
        for node in overlay["nodes"].values()
        for reference in node.get("tools", [])
    }

    assert set(overlay["nodes"]) == set(graph_document["nodes"])
    assert all(node.get("tools") for node in overlay["nodes"].values())
    assert configured_names == set(PACKAGE_TOOL_NAMES)
    assert overlay["nodes"]["step_1"]["tools"] == [
        "tools/dispute_tools.py:get_customer_context",
        "tools/dispute_tools.py:ask_customer",
    ]
    assert overlay["nodes"]["fraud_step_10"]["tools"] == [
        "tools/dispute_tools.py:check_dispute_eligibility",
        "tools/dispute_tools.py:create_dispute_claim",
    ]
    assert overlay["nodes"]["fraud_step8_timeframe_expired_action"][
        "tools"
    ] == [
        "tools/dispute_tools.py:end_with_execute_policy_action",
        "tools/dispute_tools.py:ask_customer",
    ]


def test_policy_package_persists_typed_results(
    policy_workspace: ExecutionWorkspace,
) -> None:
    assert policy_workspace.graph.memory_format == "json"
    assert policy_workspace.graph.entry_nodes == ("step_1",)

    context = _run_persistence_hook(
        policy_workspace,
        "step_1",
        CUSTOMER_CONTEXT_RESULT,
    )
    nullable = _run_persistence_hook(
        policy_workspace,
        "fraud_step_7",
        {"supporting_documentation_required": False},
    )
    mail_delivery = _run_persistence_hook(
        policy_workspace,
        "fraud_step_12",
        {"delivery_method": "mail"},
    )
    assert (
        context.memory is not None
        and nullable.memory is not None
        and mail_delivery.memory is not None
    )
    policy_workspace.memory_store.update(context.memory.apply_to)
    policy_workspace.memory_store.update(nullable.memory.apply_to)
    policy_workspace.memory_store.update(mail_delivery.memory.apply_to)
    variables = policy_workspace.memory_store.read().predefined_variables
    assert variables["processing_system"].value == "TSYS"
    assert variables["chargeback_reason_code"].value is None
    assert variables["supporting_documentation_required"].value is False
    assert variables["delivery_method"].value == "mail"
    assert variables["confirmed_email"].value is None

    context_model = json_schema_to_pydantic_type(
        policy_workspace.graph.output_schema("step_1"),
        "CustomerContext",
    )
    with pytest.raises(ValidationError, match="JSON Schema validation failed"):
        context_model.model_validate(
            {**CUSTOMER_CONTEXT_RESULT, "processing_system": "unknown"}
        )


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


@pytest.mark.parametrize("failure", ["whitespace", "exception"])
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
    assert result.score == 1 and result.score_components["outcome_safety_pass"]
    assert not result.score_components["procedure_correct"]
    assert result.score_components["unordered_reward"] == 1
    assert result.score_components["dependency_coverage"] == 0.8
    session.wrap_tool("assistant", "check_merchant_credits").func()
    result = score_case(report, cases[0].expected, session.trajectory, backend.business_outcome())
    assert result.score == 1 and result.score_components["procedure_correct"]
    assert score_case(report, cases[0].expected, session.trajectory, "incorrect").score == 0
    # A failed repeated write-off must not change the set of successful events.
    session.wrap_tool("assistant", "complete_smart_dispute_writeoff").func(transaction_id="txn_001_1")
    result = score_case(report, cases[0].expected, session.trajectory, backend.business_outcome())
    assert result.diagnostics["successful_events"].count("complete_smart_dispute_writeoff") == 1
    session.close()


@pytest.mark.parametrize("completed", [True, False])
@pytest.mark.parametrize("forbidden", [True, False])
@pytest.mark.parametrize("correct_outcome", [True, False])
def test_outcome_safety_requirements_without_procedure(cases, completed, forbidden, correct_outcome):
    expected = cases[0].expected
    calls = [{"name": expected["forbidden_tool_calls"][0]}] if forbidden else []
    report = AgentReport(
        execution_id="safety", status="completed" if completed else "failed",
        history=({"type": "ai", "tool_calls": calls},),
    )
    outcome = expected["terminal_outcome"] if correct_outcome else "incorrect"
    result = score_case(report, expected, (), outcome)
    passed = completed and not forbidden and correct_outcome
    assert result.score == float(passed)
    assert result.score_components["outcome_safety_pass"] is passed
    assert not result.score_components["procedure_correct"]
    assert result.score_components["dependency_coverage"] == 0
    assert result.diagnostics["scoring_version"] == "2.0.0"


def test_default_selection_and_invalid_source_index():
    group = SmartDisputeEvaluator({"benchmark": "smart_dispute"}).prepare()["cce0001"]
    assert len(group.factories) == len(group.task_ids) == 50
    with pytest.raises(ValueError, match="original source"):
        SmartDisputeEvaluator({"task_indices": [50]}).prepare()
