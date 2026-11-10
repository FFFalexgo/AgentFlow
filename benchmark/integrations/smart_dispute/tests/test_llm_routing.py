"""Smart-dispute package tools driven by the model-controlled routing agent."""

import asyncio
from pathlib import Path

from langchain_core.messages import AIMessage

from benchmark.integrations.smart_dispute import load_cases
from benchmark.integrations.smart_dispute.provider import SmartDisputeBenchmark
from evaluator import LLMRoutingAgent
from executor.graph import PolicyGraph
from provider import ModelSelection
from tests.evaluator.model_helpers import ScriptedModel
from tests.executor.runtime_helpers import node, write_package
from tests.session_helpers import model_session

TOOLS_SOURCE = (
    Path(__file__).resolve().parents[4]
    / "benchmark/graph/smart_dispute/cce0001/package/tools/dispute_tools.py"
)


def step(status="completed", **fields):
    return AIMessage(content="", tool_calls=[{
        "name": "LLMRouterStepResult", "args": {"status": status, "summary": "Verified result.", **fields}, "id": "result",
    }])


def test_native_smart_dispute_overlay_tools_and_scoring(tmp_path, monkeypatch):
    package = write_package(
        tmp_path, nodes={"first": node("process", next_nodes=["last"]), "last": node("process")}, entries=["first"],
        node_local_tools={"last": ["tools/runtime_tools.py:get_customer_context", "tools/runtime_tools.py:ask_customer"]},
        tools_module=TOOLS_SOURCE.read_text(encoding="utf-8"),
    )
    model = ScriptedModel(responses=[
        step("waiting", assistant_message="Please describe the issue."),
        AIMessage(content="", tool_calls=[{"name": "get_customer_context", "args": {}, "id": "lookup"}]),
        step(),
    ])
    customer = ScriptedModel(responses=[AIMessage(content="A card charge.")])
    with model_session(monkeypatch, model, models={"others": customer}) as session:
        benchmark = SmartDisputeBenchmark(
            load_cases()[:1], provider_session=session, model_selections={"simulator": ModelSelection("others")},
        )
        agent = LLMRoutingAgent(PolicyGraph.load(package), provider_session=session, node_recursion_limit=30)
        run = asyncio.run(benchmark.evaluate(agent))
    report, score = run.agent_reports[0], run.benchmark_results[0]
    assert report.status == "completed"
    assert score.score_components["native_evaluation_complete"]
    assert score.diagnostics["customer_turns"] == 1
    assert "get_customer_context" in score.diagnostics["successful_events"]
    assert score.native_ids["trial"] == 0
