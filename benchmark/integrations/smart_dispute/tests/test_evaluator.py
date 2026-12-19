"""Offline lifecycle, scoring, and policy-package checks."""

import asyncio
import json
from contextlib import ExitStack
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
from evaluator import AgentReport, AgentRequest, BaselineDeepAgent, BenchmarkResult
from evaluator.tools import ToolCallRecord, ToolSession, TrajectoryMessage
from executor.graph import PolicyGraph
from executor.hook import HookResult, NodeHook, load_hook_class
from executor.request import RunRequest
from executor.utils import json_schema_to_pydantic_type
from executor.workspace import ExecutionWorkspace
from tests.evaluator.model_helpers import ScriptedModel
from tests.session_helpers import model_session
from provider import ModelHandle, ModelMetadata, ModelProvider, ModelSelection, ProviderSession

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
def benchmark_for(monkeypatch):
    """Build benchmarks whose simulator resolves to a scripted model."""
    sessions = ExitStack()

    def make(selected, simulator, **limits):
        session = sessions.enter_context(model_session(monkeypatch, models={"others": simulator}))
        return SmartDisputeBenchmark(
            selected, provider_session=session, model_selections={"simulator": ModelSelection("others", "default")}, **limits,
        )

    yield make
    sessions.close()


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
        entry["tool_reference"].rpartition(":")[2]
        for node in overlay["nodes"].values()
        for entry in node.get("local_tools", [])
    }

    def references(node_id: str) -> list[str]:
        return [entry["tool_reference"] for entry in overlay["nodes"][node_id]["local_tools"]]

    assert set(overlay["nodes"]) == set(graph_document["nodes"])
    assert all(node.get("local_tools") for node in overlay["nodes"].values())
    assert configured_names == set(PACKAGE_TOOL_NAMES)
    assert references("step_1") == [
        "tools/dispute_tools.py:get_customer_context",
        "tools/dispute_tools.py:ask_customer",
    ]
    assert references("fraud_step_10") == [
        "tools/dispute_tools.py:check_dispute_eligibility",
        "tools/dispute_tools.py:create_dispute_claim",
    ]
    assert references("fraud_step8_timeframe_expired_action") == [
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
    no_code = _run_persistence_hook(
        policy_workspace,
        "fraud_step_7",
        {
            "chargeback_reason_code": "not_applicable",
            "supporting_documentation_required": False,
        },
    )
    mail_delivery = _run_persistence_hook(
        policy_workspace,
        "fraud_step_12",
        {"delivery_method": "mail", "confirmed_email": "not_applicable"},
    )
    assert (
        context.memory is not None
        and no_code.memory is not None
        and mail_delivery.memory is not None
    )
    policy_workspace.memory_store.update(context.memory.apply_to)
    policy_workspace.memory_store.update(no_code.memory.apply_to)
    policy_workspace.memory_store.update(mail_delivery.memory.apply_to)
    variables = policy_workspace.memory_store.read().predefined_variables
    assert variables["processing_system"].value == "TSYS"
    assert variables["chargeback_reason_code"].value == "not_applicable"
    assert variables["supporting_documentation_required"].value is False
    assert variables["delivery_method"].value == "mail"
    assert variables["confirmed_email"].value == "not_applicable"

    context_model = json_schema_to_pydantic_type(
        policy_workspace.graph.output_schema("step_1"),
        "CustomerContext",
    )
    with pytest.raises(ValidationError, match="JSON Schema validation failed"):
        context_model.model_validate(
            {**CUSTOMER_CONTEXT_RESULT, "processing_system": "unknown"}
        )


def test_policy_package_requires_not_applicable_instead_of_null(
    policy_workspace: ExecutionWorkspace,
) -> None:
    step_12 = json_schema_to_pydantic_type(
        policy_workspace.graph.output_schema("fraud_step_12"), "Step12"
    )
    step_12.model_validate({"delivery_method": "mail", "confirmed_email": "not_applicable"})
    step_12.model_validate({"delivery_method": "email", "confirmed_email": "a@example.test"})
    for invalid in (
        {"delivery_method": "mail", "confirmed_email": "null"},
        {"delivery_method": "mail", "confirmed_email": None},
        {"delivery_method": "mail"},
        {"delivery_method": "email", "confirmed_email": "not_applicable"},
    ):
        with pytest.raises(ValidationError, match="JSON Schema validation failed|validation error"):
            step_12.model_validate(invalid)

    step_7 = json_schema_to_pydantic_type(
        policy_workspace.graph.output_schema("fraud_step_7"), "Step7"
    )
    for code in ("4834", "13.3", "not_applicable"):
        step_7.model_validate(
            {"chargeback_reason_code": code, "supporting_documentation_required": False}
        )
    for code in ("null", None):
        with pytest.raises(ValidationError):
            step_7.model_validate(
                {"chargeback_reason_code": code, "supporting_documentation_required": False}
            )


def test_conversation_is_private_bounded_and_fresh_per_prepared_case(cases, benchmark_for):
    case = cases[0]
    simulator = ScriptedModel(responses=[AIMessage(content="The card ends in 4407.")])
    benchmark = benchmark_for((case,), simulator, max_ask_customer=1)
    selected = list(benchmark.cases())[0]
    first, second = benchmark.prepare_case(selected), benchmark.prepare_case(selected)
    first.open()
    second.open()
    assert not simulator._contexts
    request = AgentRequest(execution_id="private", task_id=benchmark.task_id(selected),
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


def test_baseline_receives_case_tools_without_exposing_them_to_agentflow(cases, monkeypatch):
    simulator = ScriptedModel(responses=[])

    class CapturingBaseline(BaselineDeepAgent):
        tool_names: set[str] = set()

        async def run(self, request, tools):
            self.tool_names = {tool.name for tool in tools}
            return AgentReport(
                execution_id=request.execution_id,
                status="failed",
            )

    with model_session(monkeypatch, ScriptedModel(responses=[]), models={"others": simulator}) as session:
        benchmark = SmartDisputeBenchmark(
            (cases[0],), provider_session=session, model_selections={"simulator": ModelSelection("others", "default")},
        )
        baseline = CapturingBaseline(
            provider_session=session,
            system_prompt="Follow the policy.",
            max_steps=1,
        )
        asyncio.run(benchmark.evaluate(baseline))
        assert baseline.tool_names == set(PACKAGE_TOOL_NAMES)
        assert benchmark.prepare_case(cases[0]).tools == ()


@pytest.mark.parametrize("failure", ["whitespace", "exception"])
def test_simulator_failure_preserves_delivered_dialogue(cases, monkeypatch, failure, benchmark_for):
    simulator = ScriptedModel(responses=[AIMessage(content=" " if failure == "whitespace" else "")])
    if failure == "exception":
        def fail(*args, **kwargs):
            raise OSError("Simulator unavailable.")
        monkeypatch.setattr(ScriptedModel, "invoke", fail)
    benchmark = benchmark_for((cases[0],), simulator)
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


def test_default_selection_and_invalid_source_index():
    group = SmartDisputeEvaluator({"benchmark": "smart_dispute"}).prepare()["cce0001"]
    assert len(group.factories) == len(group.task_ids) == 50
    with pytest.raises(ValueError, match="original source"):
        SmartDisputeEvaluator({"task_indices": [50]}).prepare()


def test_session_factory_isolates_customer_simulators_and_retains_usage(
    tmp_path, monkeypatch,
):
    from evaluator import evaluator as runtime

    config = tmp_path / "models.toml"
    config.write_text("""
[models.agent]
provider = "bedrock"
[models.agent.aliases.default]
[models.customer]
provider = "sagemaker"
[models.customer.aliases.default]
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
    built, scopes = [], []
    resolve = ProviderSession.resolve

    def record(session, selection, *, scope):
        scopes.append(scope)
        return resolve(session, selection, scope=scope)

    def build(session, alias, spec):
        model = ScriptedModel(responses=[AIMessage(
            content="Customer reply", response_metadata={"model_usage": {"input_tokens": 2, "output_tokens": 1}},
        )])
        built.append(model)
        session._stack.callback(model.close)
        return ModelHandle(model, ModelMetadata(alias=alias, model_id=spec.model_id, provider=spec.provider, parameters=spec.parameters, region=None))

    monkeypatch.setattr(ProviderSession, "resolve", record)
    monkeypatch.setattr(ProviderSession, "_build", build)
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: service)
    finalize = SmartDisputeBenchmark.finalize_result

    def finalizer(benchmark, case, prepared, result):
        # The first three models belong to the already-closed pre-run check session.
        assert all(model._closed == 0 for model in built[3:])
        return finalize(benchmark, case, prepared, result)

    monkeypatch.setattr(SmartDisputeBenchmark, "finalize_result", finalizer)

    class Agent(BaselineDeepAgent):
        def __init__(self, **kwargs):
            pass

        async def run(self, request, tools):
            ask = next(tool for tool in tools if tool.name == "ask_customer")
            assert ask.func("Clarify") == "Customer reply"
            assert ask.func("Confirm") == "Customer reply"
            return AgentReport(execution_id=request.execution_id, status="completed")

    monkeypatch.setattr(runtime, "BaselineDeepAgent", Agent)
    batch = SmartDisputeEvaluator({
        "provider_config": config,
        "task_indices": [0], "agents": ["baseline"],
        "workers": 1, "output_dir": tmp_path / "output",
    })
    rows = batch.run()
    assert len(rows) == 1 and all(row["status"] == "completed" for row in rows)
    for row in rows:
        simulator = row["diagnostics"]["evaluation"]["simulator"]
        assert simulator["agent_record"]["provider"] == "sagemaker"
        assert simulator["agent_record"]["model_id"] == "customer"
        assert simulator["usage"]["input_tokens"] == 4
        assert simulator["usage"]["output_tokens"] == 2
    assert [scope for scope in scopes if scope.startswith("smart_dispute/")] == ["smart_dispute/0/simulator"]
    assert len(built) == 4 and all(model._closed == 1 for model in built)
