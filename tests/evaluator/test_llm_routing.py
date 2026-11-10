"""Offline behavior checks for model-controlled graph execution."""

import asyncio

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import ValidationError

from evaluator import AgentRequest, ConversationTurn, EvaluatorTool, LLMRoutingAgent
from evaluator.llm_routing import LLMRouterStepResult
from executor.graph import PolicyGraph
from provider import ModelProvider, ModelSelection
from tests.evaluator.model_helpers import ScriptedModel
from tests.session_helpers import model_session
from tests.executor.runtime_helpers import node, write_package


def step(status="completed", **fields):
    return AIMessage(content="", tool_calls=[{
        "name": "LLMRouterStepResult", "args": {"status": status, "summary": "Verified result.", **fields}, "id": "result",
    }])


def graph(tmp_path):
    nodes = {"first": node("process", next_nodes=["second"]), "second": node("process", next_nodes=["last"]), "last": node("process")}
    for name, value in nodes.items():
        value["prompt"] = f"Local policy for {name}."
    package = write_package(tmp_path, nodes=nodes, entries=["first"])
    return PolicyGraph.load(package)


def test_selected_model_is_retained_across_tool_turns(tmp_path, scripted_model_provider):
    provider, responses, models = scripted_model_provider
    responses["executor"] = [
        AIMessage(content="", tool_calls=[{"name": "noop", "args": {}, "id": "domain-call"}]),
        step(),
    ]
    with provider.open() as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=20)
        report = asyncio.run(agent.run(
            AgentRequest(task_id="case", execution_id="run", text="Complete."),
            [EvaluatorTool(name="noop", description="Do nothing.", func=lambda: "domain fact")],
        ))
    assert report.status == "completed", report.diagnostics
    assert report.agent_record.model_id == "selected"
    assert report.agent_record.profile == "executor"
    model = models["executor"][0]
    assert len(model._contexts) == 2
    assert "domain-call" in str(model._contexts[1])
    assert "domain fact" in str(model._contexts[1])


def test_failed_profile_resolution_reports_no_attribution(tmp_path):
    config = tmp_path / "models.toml"
    config.write_text("""
[agents.other]
model = "configured"
[agents.other.models.configured]
provider = "bedrock"
""", encoding="utf-8")
    with ModelProvider(config).open() as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=10)
        report = asyncio.run(agent.run(
            AgentRequest(task_id="case", execution_id="run", text="Complete."), [],
        ))
    assert report.status == "failed"
    assert report.diagnostics["exception_type"] == "ProviderConfigurationError"
    assert report.agent_record is None and report.usage is None


def test_framework_cancellation_propagates(tmp_path, monkeypatch):
    class CancelledModel(ScriptedModel):
        def _generate(self, *args, **kwargs):
            raise asyncio.CancelledError()

    with model_session(monkeypatch, CancelledModel(responses=[])) as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=10)
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(agent.run(
                AgentRequest(task_id="case", execution_id="run", text="Complete."), [],
            ))


def test_routes_can_skip_and_revisit_with_local_prompts_and_persistent_history(tmp_path, monkeypatch):
    source = graph(tmp_path)
    original = source.graph_path.read_bytes()
    model = ScriptedModel(responses=[
        step("advance", next_node_id="last"), step("advance", next_node_id="first"), step(),
    ])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(source, provider_session=session, node_recursion_limit=20)
        for trial in range(2):
            report = asyncio.run(agent.run(AgentRequest(execution_id=str(trial), task_id="case", text="Public request."), []))
            assert report.status == "completed"
            assert [value["node_id"] for value in report.diagnostics["steps"]] == ["first", "last", "first"]
            assert report.diagnostics["max_node_steps"] == 6
            assert report.diagnostics["steps"][-1]["summary"] == "Verified result."
            assert report.output == ""
            assert report.agent_record.model_id == "fake-model"
            assert report.agent_record.provider == "bedrock"
            assert report.agent_record.profile == "executor"
    assert source.graph_path.read_bytes() == original
    assert '"second"' in model._contexts[0][0].content
    assert "Local policy" not in model._contexts[0][0].content
    assert "Local policy for first." in model._contexts[0][1].content
    assert "Local policy for last." not in str(model._contexts[0])
    assert "Local policy for first." in str(model._contexts[1])
    assert "Local policy for last." in str(model._contexts[1])
    assert len(model._contexts[0]) == len(model._contexts[3])
    assert model._tool_names == {"LLMRouterStepResult"}


@pytest.mark.parametrize("target,expected,count", [("missing", "failed", 1), ("first", "max_steps", 6)])
def test_invalid_targets_and_route_budget_are_recorded(tmp_path, monkeypatch, target, expected, count):
    model = ScriptedModel(responses=[step("advance", next_node_id=target)])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=20)
        report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), []))
    assert report.status == expected
    assert len(report.diagnostics["steps"]) == count
    assert report.history


@pytest.mark.parametrize("value", [
    {"status": "waiting"}, {"status": "advance"},
    {"status": "waiting", "assistant_message": "Ask.", "next_node_id": "first"},
    {"status": "completed", "next_node_id": "first"},
])
def test_routing_response_rejects_inconsistent_fields(value):
    with pytest.raises(ValidationError):
        LLMRouterStepResult.model_validate({"summary": "Result.", **value})


def test_invalid_response_receives_feedback_and_model_corrects_route(tmp_path, monkeypatch):
    model = ScriptedModel(responses=[step("advance"), step("advance", next_node_id="second"), step()])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=20)
        report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), []))
    assert report.status == "completed"
    assert [value["node_id"] for value in report.diagnostics["steps"]] == ["first", "second"]
    assert len(model._contexts) == 3
    assert any(isinstance(message, ToolMessage) and "Advance requires next_node_id" in message.content for message in model._contexts[1])


def test_invalid_response_corrections_exhaust_existing_recursion_budget(tmp_path, monkeypatch):
    model = ScriptedModel(responses=[step("advance")])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=12)
        report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), []))
    assert report.status == "max_steps"
    assert report.diagnostics["exception_type"] == "GraphRecursionError"
    assert report.diagnostics["steps"] == []
    assert 1 < len(model._contexts) <= 12


def test_all_overlay_and_case_tools_are_available_at_entry_and_framework_tools_are_blocked(tmp_path, monkeypatch):
    package = write_package(
        tmp_path, nodes={"first": node("process", next_nodes=["last"]), "last": node("process")}, entries=["first"],
        node_local_tools={"last": ["tools/runtime_tools.py:lookup"]},
        tools_module='from executor.tool.tool_utils import robust_tool\n\n@robust_tool("lookup")\ndef lookup() -> str:\n    """Read a fact."""\n    return "overlay fact"\n',
    )
    model = ScriptedModel(responses=[
        AIMessage(content="", tool_calls=[{"name": "lookup", "args": {}, "id": "lookup"}]),
        AIMessage(content="", tool_calls=[{"name": "write_file", "args": {"file_path": "/bad.txt", "content": "bad"}, "id": "hidden"}]),
        step(),
    ])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(PolicyGraph.load(package), provider_session=session, node_recursion_limit=30)
        report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), [
            EvaluatorTool(name="native", description="Native tool.", func=lambda: "native fact"),
        ]))
    assert report.status == "completed"
    assert model._tool_names == {"lookup", "native", "LLMRouterStepResult"}
    assert "overlay fact" in str(model._contexts[1])
    assert "Tool is unavailable." in str(model._contexts[2])
    assert not (tmp_path / "bad.txt").exists()


def test_waiting_delivers_once_and_stays_on_same_node(tmp_path, monkeypatch):
    sent = []
    model = ScriptedModel(responses=[step("waiting", assistant_message="Your ID?"), step()])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=20)
        report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), [
            EvaluatorTool(name="ask_customer", description="Ask.", func=lambda message: sent.append(message) or "ID 42."),
        ]))
    assert report.status == "completed"
    assert sent == ["Your ID?"]
    assert [value["node_id"] for value in report.diagnostics["steps"]] == ["first", "first"]
    assert "ID 42." in str(model._contexts[1])


@pytest.mark.parametrize("termination", ["completed", "max_turns"])
def test_native_customer_termination_stops_before_another_model_or_tool_call(tmp_path, monkeypatch, termination):
    sent = []

    def customer_turn(message):
        return ConversationTurn(status=termination if sent else "active")

    def ask_customer(message):
        sent.append(message)
        return "Customer finished."

    model = ScriptedModel(responses=[AIMessage(content="", tool_calls=[
        {"name": "ask_customer", "args": {"message": "Resolved."}, "id": "ask"},
    ])])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=20)
        report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case", customer_turn=customer_turn), [
            EvaluatorTool(name="ask_customer", description="Ask.", func=ask_customer),
        ]))
    assert report.status == termination
    assert sent == ["Resolved."]
    assert len(model._contexts) == 1
    assert report.read_tool_calls()[0]["name"] == "ask_customer"


def test_tool_failure_preserves_emitted_history(tmp_path, monkeypatch):
    def fail():
        raise RuntimeError("Native tool failed.")

    model = ScriptedModel(responses=[AIMessage(content="", tool_calls=[{"name": "native", "args": {}, "id": "call"}])])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=20)
        report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), [
            EvaluatorTool(name="native", description="Native.", func=fail),
        ]))
    assert report.status == "failed"
    assert report.diagnostics["exception_type"] == "RuntimeError"
    assert report.diagnostics["exception_message"] == "Native tool failed."
    assert report.read_tool_calls()[0]["name"] == "native"


def test_model_failure_preserves_usage_and_response_id(tmp_path, monkeypatch):
    pytest.importorskip("openai_codex")
    from provider.codex_provider import CodexProviderError

    error = CodexProviderError("Invalid tool arguments.")
    error.usage = {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14}
    error.provider_response_id = "turn_123"

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(ScriptedModel, "_generate", fail)
    model = ScriptedModel(responses=[step()])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=20)
        report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), []))
    assert report.status == "failed"
    assert report.diagnostics["exception_type"] == "CodexProviderError"
    assert report.diagnostics["exception_message"] == str(error)
    assert report.diagnostics["usage"] == error.usage
    assert report.diagnostics["provider_response_id"] == "turn_123"


def test_tool_loop_has_a_separate_recursion_budget(tmp_path, monkeypatch):
    model = ScriptedModel(responses=[AIMessage(content="", tool_calls=[{"name": "native", "args": {}, "id": "call"}])])
    with model_session(monkeypatch, model) as session:
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=12)
        report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), [
            EvaluatorTool(name="native", description="Native.", func=lambda: "Try again."),
        ]))
    assert report.status == "max_steps"
    assert report.diagnostics["exception_type"] == "GraphRecursionError"
    assert report.diagnostics["steps"] == []


def test_native_telecom_keeps_customer_tools_private_and_does_not_deliver_internal_summary(tmp_path, monkeypatch):
    from benchmark.integrations.tau2.provider import Tau2Benchmark, Tau2Config

    task_id = "[mobile_data_issue]airplane_mode_on|user_abroad_roaming_enabled_off[PERSONA:None]"
    customer = ScriptedModel(responses=[AIMessage(content="Please help."), AIMessage(content="Thank you.")])
    model = ScriptedModel(responses=[step("waiting", assistant_message="Please confirm the issue."), step()])
    with model_session(monkeypatch, model, models={"others": customer}) as session:
        benchmark = Tau2Benchmark(
            Tau2Config(domain="telecom", task_ids=(task_id,)),
            provider_session=session, model_selections={"simulator": ModelSelection("others")},
        )
        agent = LLMRoutingAgent(graph(tmp_path), provider_session=session, node_recursion_limit=30)
        run = asyncio.run(benchmark.evaluate(agent))
    report, score = run.agent_reports[0], run.benchmark_results[0]
    assert report.status == "completed"
    assert score.score_components["native_evaluation_complete"]
    assert "get_customer_by_id" in model._tool_names
    assert customer._tool_names
    assert not customer._tool_names & model._tool_names
    speech = [turn["content"] for turn in score.diagnostics["trajectory"] if turn["role"] == "assistant" and not turn["tool_calls"]]
    assert speech[-1] == "Please confirm the issue."
    assert "Verified result." not in speech
