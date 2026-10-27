"""Offline behavior checks for model-controlled graph execution."""

import asyncio
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import ValidationError

from evaluator import AgentRequest, ConversationTurn, EvaluatorTool, LLMRoutingAgent
from evaluator.llm_routing import LLMRouterStepResult
from executor.graph import PolicyGraph
from tests.evaluator.model_helpers import ScriptedModel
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


def test_routes_can_skip_and_revisit_with_local_prompts_and_persistent_history(tmp_path):
    source = graph(tmp_path)
    original = source.graph_path.read_bytes()
    model = ScriptedModel(responses=[
        step("advance", next_node_id="last"), step("advance", next_node_id="first"), step(),
    ])
    agent = LLMRoutingAgent(source, model=model, node_recursion_limit=20)
    for trial in range(2):
        report = asyncio.run(agent.run(AgentRequest(execution_id=str(trial), task_id="case", text="Public request."), []))
        assert report.status == "completed"
        assert [value["node_id"] for value in report.diagnostics["steps"]] == ["first", "last", "first"]
        assert report.diagnostics["max_node_steps"] == 6
        assert report.diagnostics["steps"][-1]["summary"] == "Verified result."
        assert report.output == ""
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
def test_invalid_targets_and_route_budget_are_recorded(tmp_path, target, expected, count):
    model = ScriptedModel(responses=[step("advance", next_node_id=target)])
    agent = LLMRoutingAgent(graph(tmp_path), model=model, node_recursion_limit=20)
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


def test_invalid_response_receives_feedback_and_model_corrects_route(tmp_path):
    model = ScriptedModel(responses=[step("advance"), step("advance", next_node_id="second"), step()])
    agent = LLMRoutingAgent(graph(tmp_path), model=model, node_recursion_limit=20)
    report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), []))
    assert report.status == "completed"
    assert [value["node_id"] for value in report.diagnostics["steps"]] == ["first", "second"]
    assert len(model._contexts) == 3
    assert any(isinstance(message, ToolMessage) and "Advance requires next_node_id" in message.content for message in model._contexts[1])


def test_invalid_response_corrections_exhaust_existing_recursion_budget(tmp_path):
    model = ScriptedModel(responses=[step("advance")])
    agent = LLMRoutingAgent(graph(tmp_path), model=model, node_recursion_limit=12)
    report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), []))
    assert report.status == "max_steps"
    assert report.diagnostics["exception_type"] == "GraphRecursionError"
    assert report.diagnostics["steps"] == []
    assert 1 < len(model._contexts) <= 12


def test_all_overlay_and_case_tools_are_available_at_entry_and_framework_tools_are_blocked(tmp_path):
    package = write_package(
        tmp_path, nodes={"first": node("process", next_nodes=["last"]), "last": node("process")}, entries=["first"],
        node_tools={"last": ["tools/runtime_tools.py:lookup"]},
        tools_module='from executor.tool.tool import robust_tool\n\n@robust_tool("lookup")\ndef lookup() -> str:\n    """Read a fact."""\n    return "overlay fact"\n',
    )
    model = ScriptedModel(responses=[
        AIMessage(content="", tool_calls=[{"name": "lookup", "args": {}, "id": "lookup"}]),
        AIMessage(content="", tool_calls=[{"name": "write_file", "args": {"file_path": "/bad.txt", "content": "bad"}, "id": "hidden"}]),
        step(),
    ])
    agent = LLMRoutingAgent(PolicyGraph.load(package), model=model, node_recursion_limit=30)
    report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), [
        EvaluatorTool(name="native", description="Native tool.", func=lambda: "native fact"),
    ]))
    assert report.status == "completed"
    assert model._tool_names == {"lookup", "native", "LLMRouterStepResult"}
    assert "overlay fact" in str(model._contexts[1])
    assert "Tool is unavailable." in str(model._contexts[2])
    assert not (tmp_path / "bad.txt").exists()


def test_waiting_delivers_once_and_stays_on_same_node(tmp_path):
    sent = []
    model = ScriptedModel(responses=[step("waiting", assistant_message="Your ID?"), step()])
    agent = LLMRoutingAgent(graph(tmp_path), model=model, node_recursion_limit=20)
    report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), [
        EvaluatorTool(name="ask_customer", description="Ask.", func=lambda message: sent.append(message) or "ID 42."),
    ]))
    assert report.status == "completed"
    assert sent == ["Your ID?"]
    assert [value["node_id"] for value in report.diagnostics["steps"]] == ["first", "first"]
    assert "ID 42." in str(model._contexts[1])


@pytest.mark.parametrize("termination", ["completed", "max_turns"])
def test_native_customer_termination_stops_before_another_model_or_tool_call(tmp_path, termination):
    sent = []

    def customer_turn(message):
        return ConversationTurn(status=termination if sent else "active")

    def ask_customer(message):
        sent.append(message)
        return "Customer finished."

    model = ScriptedModel(responses=[AIMessage(content="", tool_calls=[
        {"name": "ask_customer", "args": {"message": "Resolved."}, "id": "ask"},
    ])])
    agent = LLMRoutingAgent(graph(tmp_path), model=model, node_recursion_limit=20)
    report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case", customer_turn=customer_turn), [
        EvaluatorTool(name="ask_customer", description="Ask.", func=ask_customer),
    ]))
    assert report.status == termination
    assert sent == ["Resolved."]
    assert len(model._contexts) == 1
    assert report.read_tool_calls()[0]["name"] == "ask_customer"


def test_tool_failure_preserves_emitted_history(tmp_path):
    def fail():
        raise RuntimeError("Native tool failed.")

    model = ScriptedModel(responses=[AIMessage(content="", tool_calls=[{"name": "native", "args": {}, "id": "call"}])])
    agent = LLMRoutingAgent(graph(tmp_path), model=model, node_recursion_limit=20)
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
    agent = LLMRoutingAgent(graph(tmp_path), model=model, node_recursion_limit=20)
    report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), []))
    assert report.status == "failed"
    assert report.diagnostics["exception_type"] == "CodexProviderError"
    assert report.diagnostics["exception_message"] == str(error)
    assert report.diagnostics["usage"] == error.usage
    assert report.diagnostics["provider_response_id"] == "turn_123"


def test_tool_loop_has_a_separate_recursion_budget(tmp_path):
    model = ScriptedModel(responses=[AIMessage(content="", tool_calls=[{"name": "native", "args": {}, "id": "call"}])])
    agent = LLMRoutingAgent(graph(tmp_path), model=model, node_recursion_limit=12)
    report = asyncio.run(agent.run(AgentRequest(execution_id="run", task_id="case"), [
        EvaluatorTool(name="native", description="Native.", func=lambda: "Try again."),
    ]))
    assert report.status == "max_steps"
    assert report.diagnostics["exception_type"] == "GraphRecursionError"
    assert report.diagnostics["steps"] == []


def test_native_smart_dispute_overlay_tools_and_scoring(tmp_path):
    from benchmark.integrations.smart_dispute import load_cases
    from benchmark.integrations.smart_dispute.provider import SmartDisputeBenchmark

    source = Path("benchmark/graph/smart_dispute/cce0001/package/tools/dispute_tools.py")
    package = write_package(
        tmp_path, nodes={"first": node("process", next_nodes=["last"]), "last": node("process")}, entries=["first"],
        node_tools={"last": ["tools/runtime_tools.py:get_customer_context", "tools/runtime_tools.py:ask_customer"]},
        tools_module=source.read_text(encoding="utf-8"),
    )
    model = ScriptedModel(responses=[
        step("waiting", assistant_message="Please describe the issue."),
        AIMessage(content="", tool_calls=[{"name": "get_customer_context", "args": {}, "id": "lookup"}]),
        step(),
    ])
    benchmark = SmartDisputeBenchmark(load_cases()[:1], ScriptedModel(responses=[AIMessage(content="A card charge.")]))
    agent = LLMRoutingAgent(PolicyGraph.load(package), model=model, node_recursion_limit=30)
    run = asyncio.run(benchmark.evaluate(agent))
    report, score = run.agent_reports[0], run.benchmark_results[0]
    assert report.status == "completed"
    assert score.score_components["native_evaluation_complete"]
    assert score.diagnostics["customer_turns"] == 1
    assert "get_customer_context" in score.diagnostics["successful_events"]
    assert score.native_ids["trial"] == 0


def test_native_telecom_keeps_customer_tools_private_and_does_not_deliver_internal_summary(tmp_path):
    from benchmark.integrations.tau2.provider import Tau2Benchmark, Tau2Config

    task_id = "[mobile_data_issue]airplane_mode_on|user_abroad_roaming_enabled_off[PERSONA:None]"
    customer = ScriptedModel(responses=[AIMessage(content="Please help."), AIMessage(content="Thank you.")])
    benchmark = Tau2Benchmark(Tau2Config(domain="telecom", task_ids=(task_id,)), customer)
    model = ScriptedModel(responses=[step("waiting", assistant_message="Please confirm the issue."), step()])
    agent = LLMRoutingAgent(graph(tmp_path), model=model, node_recursion_limit=30)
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
