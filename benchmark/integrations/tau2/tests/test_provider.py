"""Offline provider checks for execution, customer tools, and finalized results."""

import asyncio
import json
from contextlib import ExitStack
from dataclasses import replace

import pytest
from evaluator import AgentReport, save_run_results
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import PrivateAttr

from ..dataset import _DEFAULT_DATASET_ROOT, Tau2Task, load_tasks
from evaluator.tools import validate_trajectory
from provider import ModelSelection
from tests.session_helpers import model_session
from ..provider import Tau2Benchmark, Tau2Case, Tau2Config
from ..usersim import OUT_OF_SCOPE, STOP, TRANSFER

SELECTIONS = {"simulator": ModelSelection("others"), "judge": ModelSelection("judge")}

CASE_IDS = {
    "retail": ("0", "1", "2", "3", "4"),
    "telecom": (
        "[mobile_data_issue]airplane_mode_on|user_abroad_roaming_enabled_off[PERSONA:None]",
        "[mobile_data_issue]airplane_mode_on|data_mode_off[PERSONA:None]",
        "[mobile_data_issue]airplane_mode_on|bad_network_preference[PERSONA:Hard]",
        "[mobile_data_issue]data_saver_mode_on|user_abroad_roaming_enabled_off[PERSONA:Easy]",
        "[mobile_data_issue]bad_network_preference|user_abroad_roaming_enabled_off[PERSONA:Hard]",
    ),
}


class ScriptedModel(FakeMessagesListChatModel):
    _tool_names: set[str] = PrivateAttr(default_factory=set)
    _seen: list = PrivateAttr(default_factory=list)

    def bind_tools(self, tools, **kwargs):
        self._tool_names = {tool.name for tool in tools}
        return self

    def invoke(self, messages):
        self._seen.append(list(messages))
        return super().invoke(messages)


@pytest.fixture
def prepare(monkeypatch):
    """Open real cases and close them even when an assertion fails."""
    cases = []
    sessions = ExitStack()

    def open_case(task, customer, **limits):
        session = sessions.enter_context(model_session(monkeypatch, models={"others": customer}))
        benchmark = Tau2Benchmark(Tau2Config(domain=task.domain, **limits), provider_session=session, model_selections=SELECTIONS)
        case = benchmark.prepare_case(Tau2Case(task, 0))
        cases.append(case)
        case.open()
        return case

    yield open_case
    for case in cases:
        case.close()
    sessions.close()


@pytest.fixture
def benchmark_for(monkeypatch):
    """Build benchmarks whose simulator and judge resolve to scripted models."""
    sessions = ExitStack()

    def make(config, customer, judge=None, selections=SELECTIONS):
        models = {"others": customer} | ({"judge": judge} if judge is not None else {})
        session = sessions.enter_context(model_session(monkeypatch, models=models))
        return Tau2Benchmark(config, provider_session=session, model_selections=selections)

    yield make
    sessions.close()


def reference_models(task):
    actions = (task.raw.get("evaluation_criteria") or {}).get("actions") or []
    responses = [AIMessage(content="Please help.")]
    for i, action in enumerate(actions):
        if action.get("requestor", "assistant") == "user":
            responses.extend([AIMessage(content="", tool_calls=[dict(id=f"customer_{i}", name=action["name"], args=action["arguments"])]), AIMessage(content="Done.")])
    assertions = (task.raw.get("evaluation_criteria") or {}).get("nl_assertions") or []
    judge = ScriptedModel(responses=[AIMessage(content=json.dumps({"results":[dict(expectedOutcome=a, reasoning="Scripted fixture", metExpectation=True) for a in assertions]}))])
    return ScriptedModel(responses=responses), judge


def test_agentflow_tools_remain_bound_to_the_prepared_case(tmp_path, monkeypatch, prepare):
    """Exercise real node dispatch and domain state through the existing bridge."""
    from evaluator import AgentFlow, AgentRequest
    from tests.evaluator.model_helpers import ScriptedModel as AgentModel
    from tests.executor.runtime_helpers import create_workspace, node
    from tests.session_helpers import model_session

    _, package = create_workspace(tmp_path, nodes={"exchange": node("process")}, entries=["exchange"])
    task = load_tasks("retail", task_ids=("0",))[0]
    action = next(a for a in task.raw["evaluation_criteria"]["actions"] if a["name"] == "exchange_delivered_order_items")
    arguments = action["arguments"]
    model = AgentModel(responses=[
        AIMessage(content="", tool_calls=[dict(id="lookup", name="get_order_details", args={"order_id": arguments["order_id"]})]),
        AIMessage(content="", tool_calls=[dict(id="exchange", name=action["name"], args=arguments)]),
        AIMessage(content="", tool_calls=[dict(id="ask", name="ask_customer", args={"message": "Your exchange is arranged."})]),
        AIMessage(content="", tool_calls=[dict(id="result", name="Submit_Result_exchange", args={"summary": "Exchange arranged."})]),
    ])
    customer = ScriptedModel(responses=[AIMessage(content="Please help."), AIMessage(content="Thank you.")])
    source = _DEFAULT_DATASET_ROOT / "domains/retail/db.json"
    original = source.read_bytes()
    prepared = prepare(task, customer)
    assert prepared.text == (
        "Help the customer with their retail support request. "
        "Use ask_customer for customer communication and requests for missing information."
    )
    untouched = prepare(task, ScriptedModel(responses=[AIMessage(content="Please help.")]))

    async def run(session):
        async with AgentFlow(package, provider_session=session, workspace_store_root=tmp_path / "agent") as agent:
            return await agent.run(
                AgentRequest(execution_id="bound_tools", task_id=task.id, text=prepared.text, conversation=prepared.conversation),
                prepared.tools,
            )

    with model_session(monkeypatch, model) as session:
        report = asyncio.run(run(session))
    assert report.status == "completed"
    assert any(message.content == "Please help." for message in model._contexts[0])
    assert any(message.content == prepared.text for message in model._contexts[0])
    order = prepared._objects["agent"].db.orders[arguments["order_id"]]
    assert order.status == "exchange requested"
    assert order.exchange_items == sorted(arguments["item_ids"])
    assert untouched._objects["agent"].db.orders[arguments["order_id"]].status == "delivered"
    assert source.read_bytes() == original
    validate_trajectory(tuple(prepared.trajectory))
    calls = [call for turn in prepared.trajectory for call in turn.tool_calls]
    assert [call.name for call in calls] == ["get_order_details", action["name"]]
    assert len([turn for turn in prepared.trajectory if turn.role == "tool"]) == 2
    assert [(turn.role, turn.content) for turn in prepared.trajectory[-2:]] == [
        ("assistant", "Your exchange is arranged."), ("user", "Thank you."),
    ]
    assert "ask_customer" in model._tool_names
    assert prepared.evaluate(report).score_components["native_evaluation_complete"]
    with pytest.raises(ValueError):
        prepared._objects["agent"].get_order_details("missing")


@pytest.mark.parametrize("domain,task_id", [(d, id) for d, ids in CASE_IDS.items() for id in ids[:2]])
def test_reference_actions_execute_through_exposed_tools(domain, task_id, benchmark_for):
    task = load_tasks(domain, task_ids=(task_id,))[0]
    customer, judge = reference_models(task)
    benchmark = benchmark_for(Tau2Config(domain=domain, task_ids=(task_id,)), customer, judge)

    class Agent:
        async def run(self, request, tools):
            exposed = {tool.name: tool for tool in tools}
            for action in task.raw["evaluation_criteria"]["actions"]:
                if action.get("requestor", "assistant") == "user":
                    exposed["ask_customer"].func("Please perform the next device action.")
                else:
                    exposed[action["name"]].func(**action["arguments"])
                    # Native reference evaluation continues after business errors.
            return AgentReport(execution_id=request.execution_id, status="completed", output="Resolved. " + " ".join(task.communicate_info))

    run = asyncio.run(benchmark.evaluate(Agent()))
    result = run.benchmark_results[0]
    assert result.score_components["native_evaluation_complete"], result
    assert result.score == 1, result
    assert result.score_components["db_match"] is True
    assert all(c["met"] for c in result.score_components["checks"])
    assert result.native_ids == {"index": task.index, "task_id": task.id, "trial": 0}
    assert result.score_components["scoring_mode"] == "native"
    assert result.score_components["reward_basis"] == task.raw["evaluation_criteria"]["reward_basis"]
    assert result.diagnostics["trajectory_version"] == 1
    assert result.diagnostics["trajectory"][-1]["content"].startswith("Resolved.")


@pytest.mark.parametrize("domain", ["retail", "telecom"])
def test_omitting_writes_fails_without_mutating_final_state(domain, prepare):
    task = load_tasks(domain, task_ids=(CASE_IDS[domain][0],))[0]
    customer = ScriptedModel(responses=[AIMessage(content="Please help.")])
    prepared = prepare(task, customer)
    before = {role: instance.db.model_dump() for role, instance in prepared._objects.items()}
    report = AgentReport(execution_id="fixture", status="completed", output="Delivered final text")
    first = prepared.evaluate(report)
    second = prepared.evaluate(report)
    assert first.score == second.score == 0
    assert first.score_components["native_evaluation_complete"]
    assert sum(m.content == report.output for m in prepared.trajectory) == 1
    assert before == {role: instance.db.model_dump() for role, instance in prepared._objects.items()}


@pytest.mark.parametrize("phase", ["preparation", "opening", "evaluation"])
def test_failures_preserve_identity_and_private_inputs(tmp_path, phase, benchmark_for):
    task = load_tasks("retail", task_ids=("2",))[0]
    customer, judge = reference_models(task)
    selections = SELECTIONS
    if phase == "opening":
        class BrokenCustomer(ScriptedModel):
            def invoke(self, messages):
                raise RuntimeError("private simulator prompt")
        customer = BrokenCustomer(responses=[])
    elif phase == "preparation":
        judge, selections = None, {"simulator": SELECTIONS["simulator"]}
    elif phase == "evaluation":
        judge = ScriptedModel(responses=[AIMessage(content="invalid")])
    benchmark = benchmark_for(Tau2Config(domain="retail", task_ids=("2",)), customer, judge, selections)
    class Agent:
        async def run(self, request, tools):
            return AgentReport(execution_id=request.execution_id, status="completed", output="Delivered")
    run = asyncio.run(benchmark.evaluate(Agent()))
    result = run.benchmark_results[0]
    assert result.native_ids == {"index": 2, "task_id": "2", "trial": 0}
    assert not result.score_components["native_evaluation_complete"]
    assert result.terminal_reason == ("preparation_error" if phase == "opening" else phase + "_error")
    assert result.diagnostics["trajectory_version"] == 1
    assert result.score_components["nl_reward"] is None
    if phase == "opening":
        assert result.diagnostics["trajectory"][0]["role"] == "assistant"
        assert "private simulator prompt" not in run.model_dump_json()
    if phase == "evaluation":
        assert result.score_components["action_reward"] is not None
        assert result.score_components["checks"]
        assert result.diagnostics["component"] == "nl"
        assert result.diagnostics["exception_type"] == "JSONDecodeError"
        assert result.diagnostics["native_termination"] == "agent_stop"
        assert result.diagnostics["trajectory"][-1]["content"] == "Delivered"
    save_run_results(run, tmp_path, {"domain":"retail"})
    for path in tmp_path.rglob("*.json"):
        content = path.read_text(encoding="utf-8")
        assert all(assertion not in content for assertion in task.raw["evaluation_criteria"]["nl_assertions"])


def test_customer_limit_prevents_further_writes(prepare):
    task = load_tasks("retail", task_ids=("0",))[0]
    customer = ScriptedModel(responses=[AIMessage(content="Please help.")])
    prepared = prepare(task, customer, max_ask_customer=1)
    tools = {tool.name:tool for tool in prepared.tools}
    action = next(a for a in task.raw["evaluation_criteria"]["actions"] if a["name"] == "exchange_delivered_order_items")
    tools["ask_customer"].func("One")
    tools["ask_customer"].func("Two")
    with pytest.raises(ValueError):
        tools[action["name"]].func(**action["arguments"])
    result = prepared.evaluate(AgentReport(execution_id="old", status="completed"))
    assert result.score == 0 and result.terminal_reason == "max_steps"


@pytest.mark.parametrize("allowed", [[], ["toggle_airplane_mode"], ["unknown"]])
def test_simulator_tool_restrictions(allowed, prepare):
    task = load_tasks("telecom", task_ids=(CASE_IDS["telecom"][0],))[0]
    task = replace(task, raw={**task.raw, "user_tools": allowed})
    customer = ScriptedModel(responses=[AIMessage(content="Please help.")])
    if allowed == ["unknown"]:
        with pytest.raises(ValueError, match="Unknown customer"):
            prepare(task, customer)
    else:
        prepared = prepare(task, customer)
        assert customer._tool_names == set(allowed)
        assert "toggle_airplane_mode" not in {t.name for t in prepared.tools}


def test_telecom_sync_runs_automatically_after_both_roles_tools(prepare):
    task = load_tasks("telecom", task_ids=(CASE_IDS["telecom"][0],))[0]
    customer = ScriptedModel(responses=[
        AIMessage(content="Please help."),
        AIMessage(content="Private device reasoning", tool_calls=[dict(id="payment_1", name="make_payment", args={})]),
        AIMessage(content="Paid."),
    ])
    prepared = prepare(task, customer)
    exposed = {tool.name: tool for tool in prepared.tools}
    account, phone = prepared._objects["agent"], prepared._objects["simulator"]
    person = account.get_customer_by_phone(phone.surroundings.phone_number)
    line = account._get_line_by_phone(phone.surroundings.phone_number)
    bill = account._get_bill_by_id(person.bill_ids[0])
    assert "sync_telecom" not in exposed
    assert "sync_telecom" not in customer._tool_names

    exposed["enable_roaming"].func(customer_id=person.customer_id, line_id=line.line_id)
    assert phone.surroundings.roaming_allowed is True
    exposed["send_payment_request"].func(customer_id=person.customer_id, bill_id=bill.bill_id)
    assert phone.surroundings.payment_request.bill_id == bill.bill_id
    exposed["ask_customer"].func("Please pay the requested bill.")
    assert bill.status == "Paid"
    assert phone.surroundings.payment_request is None
    assert [message.content for message in prepared.conversation()][1:] == [
        "Please help.", "Please pay the requested bill.", "Paid.",
    ]
    assert "Please help." not in prepared.text
    assert any(message.content == "Private device reasoning" for message in prepared.trajectory)
    assert any(message.role == "tool" and message.requestor == "user" for message in prepared.trajectory)
    validate_trajectory(prepared.trajectory)


@pytest.mark.parametrize("failure", ["exception", "invalid_result"])
@pytest.mark.parametrize("role", ["agent", "simulator"])
def test_unexpected_tool_error_cannot_be_reported_as_complete(monkeypatch, failure, role, benchmark_for):
    from tau2.domains.retail.tools import RetailTools
    from tau2.domains.telecom.user_tools import TelecomUserTools
    from tau2.environment.toolkit import ToolType, is_tool
    @is_tool(ToolType.READ)
    def broken(self) -> str:
        """A broken business tool."""
        if failure == "invalid_result":
            return object()
        raise RuntimeError("private implementation detail")
    monkeypatch.setattr(RetailTools if role == "agent" else TelecomUserTools, "broken", broken, raising=False)
    customer = ScriptedModel(responses=[
        AIMessage(content="Hello"),
        AIMessage(content="", tool_calls=[dict(id="broken_call", name="broken", args={})]),
    ])
    domain = "retail" if role == "agent" else "telecom"
    benchmark = benchmark_for(Tau2Config(domain=domain, task_ids=(CASE_IDS[domain][0],)), customer)
    class Agent:
        async def run(self, request, tools):
            with pytest.raises((RuntimeError, ValueError)):
                exposed = {tool.name: tool for tool in tools}
                if role == "agent":
                    exposed["broken"].func()
                else:
                    exposed["ask_customer"].func("Use the device tool.")
            return AgentReport(execution_id=request.execution_id, status="completed")
    result = asyncio.run(benchmark.evaluate(Agent())).benchmark_results[0]
    assert result.terminal_reason == "evaluation_error"
    assert not result.score_components["native_evaluation_complete"]
    assert "private implementation detail" not in result.model_dump_json()
    tool_results = [m for m in result.diagnostics["trajectory"] if m["role"] == "tool"]
    assert len(tool_results) == 1 and tool_results[0]["error"]
    assert tool_results[0]["requestor"] == ("assistant" if role == "agent" else "user")


def test_business_error_retains_mutations(monkeypatch, prepare):
    from tau2.domains.retail.tools import RetailTools
    from tau2.environment.toolkit import ToolType, is_tool
    @is_tool(ToolType.WRITE)
    def write_then_fail(self, order_id: str) -> str:
        """Write then report a business error."""
        self.db.orders[order_id].status = "canceled"
        raise ValueError("Business rejection after a write")
    monkeypatch.setattr(RetailTools, "write_then_fail", write_then_fail, raising=False)
    task = load_tasks("retail", task_ids=("0",))[0]
    model = ScriptedModel(responses=[AIMessage(content="Please help")])
    prepared = prepare(task, model)
    order = next(iter(prepared._objects["agent"].db.orders.values()))
    result = next(t for t in prepared.tools if t.name == "write_then_fail").func(order_id=order.order_id)
    assert result.startswith("Error:")
    assert order.status == "canceled"
    assert prepared.trajectory[-1].error
    assert prepared._session.execution_error is None


@pytest.mark.parametrize("criteria", ["invalid", {"reward_basis":"DB"}, {"reward_basis":[{}]}])
def test_invalid_native_criteria_still_produces_identified_preparation_failure(tmp_path, criteria, benchmark_for):
    folder = tmp_path / "domains/retail"
    folder.mkdir(parents=True)
    (folder / "tasks.json").write_text(json.dumps([{"id":"fixture", "evaluation_criteria":criteria}]), encoding="utf-8")
    model = ScriptedModel(responses=[])
    benchmark = benchmark_for(Tau2Config(domain="retail", dataset_root=tmp_path), model)
    result = asyncio.run(benchmark.evaluate(object())).benchmark_results[0]
    assert result.terminal_reason == "preparation_error"
    assert result.native_ids == {"index":0, "task_id":"fixture", "trial":0}
    assert result.score_components["reward_basis"] is None
    assert not result.score_components["native_evaluation_complete"]
    assert result.score_components["checks"] == []
    assert result.score_components["environment_reward"] is None
    assert result.diagnostics["trajectory_version"] == 1
    assert result.diagnostics["trajectory"] == []


@pytest.mark.parametrize("status,complete", [("blocked",True), ("needs_review",True), ("max_steps",True), ("failed",False)])
def test_premature_native_zero_differs_from_shared_agent_failure(status, complete, benchmark_for):
    model = ScriptedModel(responses=[AIMessage(content="Please help")])
    benchmark = benchmark_for(Tau2Config(domain="retail", task_ids=("0",)), model)
    class Agent:
        async def run(self, request, tools):
            return AgentReport(execution_id=request.execution_id, status=status)
    result = asyncio.run(benchmark.evaluate(Agent())).benchmark_results[0]
    assert result.score == 0
    assert result.score_components["native_evaluation_complete"] is complete
    assert result.score_components["environment_reward"] is None
    assert result.diagnostics["trajectory"]


@pytest.mark.parametrize("token", [STOP, TRANSFER, OUT_OF_SCOPE])
@pytest.mark.parametrize("stop_at_opening", [True, False])
def test_customer_stop_prevents_further_model_calls(token, stop_at_opening, prepare):
    responses = [AIMessage(content=token)]
    if not stop_at_opening:
        responses.insert(0, AIMessage(content="Please help."))
    customer = ScriptedModel(responses=responses)
    task = Tau2Task(id="stop", domain="retail", instructions="", raw={"id": "stop"})
    case = prepare(task, customer)
    ask = next(t.func for t in case.tools if t.name == "ask_customer")
    if not stop_at_opening:
        assert ask("Anything else?") == token
    assert "no longer available" in ask("Another question?")
    assert len(customer._seen) == len(responses)
    result = case.evaluate(AgentReport(execution_id="stop", status="completed"))
    assert result.terminal_reason == "user_stop"
    assert result.score_components["native_evaluation_complete"]


@pytest.mark.parametrize("scenario", [
    "multi", "unknown", "invalid_args", "duplicate", "limit", "stop",
])
def test_customer_tool_loop_records_ids_errors_and_limits(scenario, monkeypatch, prepare):
    from tau2.domains.telecom.user_tools import TelecomUserTools
    from tau2.environment.toolkit import ToolType, is_tool

    writes = []
    @is_tool(ToolType.WRITE)
    def change(self, value: int) -> str:
        """Record a device change."""
        writes.append(value)
        return "changed"
    monkeypatch.setattr(TelecomUserTools, "change", change, raising=False)
    first = dict(id="original_1", name="unknown" if scenario == "unknown" else "change", args={"value": 1})
    if scenario == "invalid_args":
        first["args"] = {"value": "invalid"}
    calls = [first]
    if scenario in {"multi", "duplicate"}:
        calls.append(dict(id="original_1" if scenario == "duplicate" else "original_2", name="change", args={"value": 2}))
    response = AIMessage(content="###STOP###" if scenario == "stop" else "Changing settings", tool_calls=calls)
    responses = [response, AIMessage(content="", tool_calls=[dict(id="again", name="change", args={"value": 3})])] if scenario == "limit" else [response, AIMessage(content="Done")]
    model = ScriptedModel(responses=responses)
    task = Tau2Task(id="loop", domain="telecom", instructions="fixture", raw={"id": "loop", "user_tools": ["change"]})
    if scenario == "duplicate":
        with pytest.raises(ValueError, match="unique"):
            prepare(task, model)
        assert writes == []
        return
    case = prepare(task, model, max_user_tool_turns=1)
    assert model._tool_names == {"change"}
    validate_trajectory(tuple(case.trajectory))
    results = [m for m in case.trajectory if m.role == "tool"]
    if scenario == "multi":
        assert writes == [1, 2]
        assert [m.id for m in results] == ["original_1", "original_2"]
    elif scenario in {"unknown", "invalid_args"}:
        assert writes == []
        assert len(results) == 1 and results[0].error
        assert case._session.execution_error is None
    elif scenario == "stop":
        assert writes == [] and not results
    else:
        assert writes == [1] and case._user.limit_reached
    if results:
        turn = next(m for m in case.trajectory if m.tool_calls)
        assert turn.content == "Changing settings"
        assert len(turn.tool_calls) == len(results)
        messages = [m for m in model._seen[-1] if isinstance(m, ToolMessage)]
        assert [(m.tool_call_id, m.content, m.status) for m in messages] == [
            (r.id, r.content, "error" if r.error else "success") for r in results
        ]


@pytest.mark.parametrize("domain", ["retail", "telecom"])
def test_baseline_delivers_text_and_resumes_native_tools_in_one_run(domain, monkeypatch):
    from evaluator import BaselineDeepAgent
    from evaluator import baseline as runtime
    from tests.evaluator.model_helpers import ScriptedModel as AgentModel
    from tests.session_helpers import model_session
    from ..evaluator import load_baseline_prompt

    task = load_tasks(domain, task_ids=(CASE_IDS[domain][0],))[0]
    if domain == "retail":
        action = next(action for action in task.raw["evaluation_criteria"]["actions"] if "order_id" in action["arguments"])
        name, arguments = "get_order_details", {"order_id": action["arguments"]["order_id"]}
    else:
        name, arguments = "get_customer_by_id", {"customer_id": "missing-offline-customer"}
    customer = ScriptedModel(responses=[
        AIMessage(content="Please help."), AIMessage(content="Yes, please check."), AIMessage(content=STOP),
    ])
    config = Tau2Config(domain=domain, task_ids=(task.id,))
    model = AgentModel(responses=[
        AIMessage(content="May I check the details?"),
        AIMessage(content="", tool_calls=[dict(name=name, args=arguments, id="lookup")]),
        AIMessage(content="Here are the details."),
    ])
    builds = []
    create = runtime.create_deep_agent

    def build(**kwargs):
        builds.append(kwargs)
        return create(**kwargs)

    monkeypatch.setattr(runtime, "create_deep_agent", build)
    prompt = load_baseline_prompt(config)
    with model_session(monkeypatch, model, models={"others": customer}) as session:
        benchmark = Tau2Benchmark(config, provider_session=session, model_selections=SELECTIONS)
        result = asyncio.run(benchmark.evaluate(BaselineDeepAgent(provider_session=session, system_prompt=prompt, max_steps=80)))
    report, score = result.agent_reports[0], result.benchmark_results[0]
    assert len(builds) == 1
    assert report.status == "completed"
    assert report.output == "Here are the details."
    assert score.terminal_reason == "user_stop"
    assert score.score_components["native_evaluation_complete"]
    assert len(model._contexts) == 3 and len(customer._seen) == 3
    assert model._tool_choices == ["auto"] * 3
    assert all(context[0].text == prompt for context in model._contexts)
    assert not any("Use ask_customer" in message.text for message in model._contexts[0])
    assert model._tool_names == {tool.name for tool in builds[0]["tools"]}
    assert not model._tool_names & {"ask_customer", "task", "execute", "write_file", "read_file", "write_todos"}
    assert any(message.type == "human" and message.text == "Yes, please check." for message in model._contexts[1])
    assert any(isinstance(message, ToolMessage) and message.tool_call_id == "lookup" for message in model._contexts[2])
    trajectory = score.diagnostics["trajectory"]
    assert [turn["content"] for turn in trajectory if turn["role"] == "assistant" and not turn["tool_calls"]] == [
        "Hello, thank you for contacting support. How can I help you today?",
        "May I check the details?", "Here are the details.",
    ]
    assert report.history[-1]["type"] == "human" and report.history[-1]["data"]["content"] == STOP


@pytest.mark.parametrize("stop_at_opening", [True, False])
def test_baseline_respects_native_customer_stops(stop_at_opening, monkeypatch, prepare):
    token = STOP
    from evaluator import AgentRequest, BaselineDeepAgent
    from tests.evaluator.model_helpers import ScriptedModel as AgentModel
    from tests.session_helpers import model_session

    customer = ScriptedModel(responses=[
        *([] if stop_at_opening else [AIMessage(content="Please help.")]), AIMessage(content=token),
    ])
    case = prepare(Tau2Task(id="stop", domain="retail", instructions="", raw={"id": "stop"}), customer)
    model = AgentModel(responses=[AIMessage(content="Anything else?")])
    with model_session(monkeypatch, model) as session:
        agent = BaselineDeepAgent(provider_session=session, system_prompt="Assist.", max_steps=80)
        report = asyncio.run(agent.run(AgentRequest(
            execution_id="stop", task_id="stop", conversation=case.conversation, customer_turn=case.customer_turn,
        ), case.tools))
    assert report.status == "completed"
    assert len(model._contexts) == int(not stop_at_opening)
    assert case.evaluate(report).terminal_reason == "user_stop"


@pytest.mark.parametrize("failure", ["customer_budget", "customer_tool_budget", "provider"])
def test_baseline_customer_limits_and_failure_keep_delivered_trajectory(failure, monkeypatch, prepare):
    from evaluator import AgentRequest, BaselineDeepAgent
    from tests.evaluator.model_helpers import ScriptedModel as AgentModel
    from tests.session_helpers import model_session

    class Customer(ScriptedModel):
        def invoke(self, messages):
            if failure == "provider" and self.i == 1:
                raise ConnectionError("offline simulator failure")
            return super().invoke(messages)

    responses = [AIMessage(content="Please help.")]
    if failure == "customer_tool_budget":
        responses.extend(AIMessage(content="", tool_calls=[dict(name="check_status", args={}, id=f"device-{i}")]) for i in range(2))
    else:
        responses.append(AIMessage(content="Please continue."))
    customer = Customer(responses=responses)
    task = Tau2Task(id="limits", domain="telecom", instructions="", raw={"id": "limits"})
    case = prepare(task, customer, max_ask_customer=1, max_user_tool_turns=1)
    model = AgentModel(responses=[AIMessage(content="Please check your device.")])
    with model_session(monkeypatch, model) as session:
        report = asyncio.run(BaselineDeepAgent(provider_session=session, system_prompt="Assist.", max_steps=80).run(AgentRequest(
            execution_id="limits", task_id="limits", conversation=case.conversation, customer_turn=case.customer_turn,
        ), case.tools))
    assert report.status == ("failed" if failure == "provider" else "max_turns")
    assert len(model._contexts) == 1
    assert sum(turn.role == "assistant" and turn.content == "Please check your device." for turn in case.trajectory) == 1
    assert not any("limit reached" in (turn.content or "") for turn in case.trajectory)
    assert any(message["type"] == "ai" and message["data"]["content"] == "Please check your device." for message in report.history)
    if failure == "provider":
        assert report.diagnostics["exception_type"] == "ConnectionError"
    else:
        assert case.evaluate(report).terminal_reason == "max_steps"
        assert len(customer._seen) == (3 if failure == "customer_tool_budget" else 2)
