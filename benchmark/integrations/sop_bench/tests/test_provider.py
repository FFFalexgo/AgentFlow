"""Exercise native referral-abuse functions and scoring through the shared bridge."""

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from benchmark.integrations.sop_bench import SOPBench
from benchmark.integrations.sop_bench.provider import SOPPreparedCase
from evaluator import AgentReport, save_run_results
from executor.graph import PolicyGraph
from executor.node.node import build_node_result_model


@pytest.fixture
def prepared_sop_case():
    benchmark = SOPBench(task_ids=("0",))
    prepared = benchmark.prepare_case(next(iter(benchmark.cases())))
    prepared.open()
    try:
        yield prepared
    finally:
        prepared.close()


def _history_report(tmp_path, entries):
    history = tmp_path / "node-history.json"
    history.write_text(json.dumps({"entries": entries}), encoding="utf-8")
    return AgentReport(
        execution_id="graph", status="completed", artifacts={"history": str(history)},
    )


def test_source_selection_and_case_owned_native_tools():
    benchmark = SOPBench(task_ids=("1", "0"), num_trials=2)
    assert len(SOPBench().tasks) == 200
    assert [(task.index, trial) for task, trial in benchmark.cases()] == [(1, 0), (1, 1), (0, 0), (0, 1)]
    task = list(benchmark.cases())[-1]
    first, second = benchmark.prepare_case(task), benchmark.prepare_case(task)
    try:
        first.open()
        second.open()
        assert first.manager is not second.manager and first.manager.df is not second.manager.df
        assert json.loads(first.documents[0].content) == {"account_id": "ACC100000"}
        definitions = json.loads((benchmark.folder / "toolspecs.json").read_text())
        assert [tool.name for tool in first.tools] == [entry["toolSpec"]["name"] for entry in definitions]
        outputs = {tool.name: json.loads(tool.func(account_id="ACC100000")) for tool in first.tools}
        assert outputs["investigate_account"]["connected_accounts"] == 28
        assert outputs["analyze_traffic_patterns"]["payment_method_shared"] is False
        assert outputs["analyze_temporal_patterns"]["registration_burst_detected"] is False
        assert outputs["get_violation_history"]["account_rehabilitation_status"] == "None"
        assert outputs["get_violation_history"]["last_violation_date"] is None
        assert outputs["get_financial_impact"]["customer_complaint_count"] == 3
        assert all("final_decision" not in value and "enforcement_action" not in value for value in outputs.values())
        assert len(first.session.trajectory) == 12 and not second.session.trajectory
        tool = first.tools[0]
        assert "Error:" in tool.func(account_id="missing")
        assert first.session.trajectory[-1].error and first.session.execution_error is None
    finally:
        first.close()
        second.close()
    with pytest.raises(ValueError, match="closed"):
        tool.func(account_id="ACC100000")


@pytest.mark.parametrize("ids", [("200",), ("0", "0"), ()])
def test_invalid_source_ids(ids):
    with pytest.raises(ValueError, match="Task IDs"):
        SOPBench(task_ids=ids)


def test_native_tool_statistics_and_saved_evidence(tmp_path):
    class Agent:
        async def run(self, request, tools):
            assert "ACC100000" in request.text
            tools[0].func(account_id="ACC100000")
            tools[0].func(account_id="missing")
            return AgentReport(execution_id=request.execution_id, status="completed", output="<final_decision>Account Closure</final_decision>")

    run = asyncio.run(SOPBench(task_ids=("0",)).evaluate(Agent()))
    result = run.benchmark_results[0]
    assert result.score == 1 and result.score_components["native_evaluation_complete"]
    assert result.score_components["tool_call_count"] == 2
    assert result.score_components["tool_accuracy"] == 0.5
    assert result.native_ids["account_id"] == "ACC100000" and result.native_ids["index"] == 0
    rows = save_run_results(run, tmp_path, {"source": "offline"})
    saved = json.loads(Path(rows[0]["result"]).read_text())
    assert saved["score"] == 1
    assert "expected_output" not in saved["diagnostics"]["evaluation"]
    assert len(saved["diagnostics"]["evaluation"]["trajectory"]) == 4


@pytest.mark.parametrize("output,score", [
    ("<final_decision>Account Closure</final_decision>", 1),
    ('{"final_decision": "account_closure"}', 1),
    ("<final_decision>No Action</final_decision>", 0),
    ("", 0),
])
def test_native_decision_uses_baseline_output(prepared_sop_case, output, score):
    report = AgentReport(execution_id="baseline", status="completed", output=output)
    result = prepared_sop_case.evaluate(report)
    assert result.score == score and result.score_components["native_evaluation_complete"]
    assert prepared_sop_case.evaluate(report.model_copy(update={"status": "blocked"})).score == 0


@pytest.mark.parametrize("summary", [
    "The account decision is ready.",
    "<final_decision>No Action</final_decision>",
    "",
])
@pytest.mark.parametrize("decision,score", [("Account Closure", 1), ("No Action", 0)])
def test_agentflow_scores_terminal_structured_decision(prepared_sop_case, tmp_path, summary, decision, score):
    report = _history_report(tmp_path, [
        {"node_id": "emit_final_decision_xml", "status": "failed", "result": None},
        {"node_id": "emit_final_decision_xml", "status": "completed", "result": {
            "summary": summary,
            "structured_result": {"final_decision_xml": f"<final_decision>{decision}</final_decision>"},
        }},
        {"node_id": "another_node", "status": "completed", "result": {
            "summary": "<final_decision>Account Closure</final_decision>",
        }},
    ])
    report = report.model_copy(update={"output": "<final_decision>Account Closure</final_decision>"})
    result = prepared_sop_case.evaluate(report)
    assert result.score == score
    assert result.score_components["native_evaluation_complete"]
    assert result.diagnostics["output_format"] == "xml_single"


@pytest.mark.parametrize("structured", [
    None, {}, {"final_decision_xml": None}, {"final_decision_xml": 7},
    {"final_decision_xml": ""}, {"final_decision_xml": "Account Closure"},
    {"final_decision_xml": "<final_decision>Account Closure"},
    {"final_decision_xml": "<final_decision> </final_decision>"},
    {"final_decision_xml": "<final_decision>Account Closure</final_decision> trailing text"},
])
def test_agentflow_rejects_invalid_decision_without_summary_fallback(prepared_sop_case, tmp_path, structured):
    report = _history_report(tmp_path, [{
        "node_id": "emit_final_decision_xml", "status": "completed",
        "result": {"summary": "<final_decision>Account Closure</final_decision>", "structured_result": structured},
    }])
    report = report.model_copy(update={"output": "<final_decision>Account Closure</final_decision>"})
    with pytest.raises(ValueError, match="structured_result.final_decision_xml"):
        prepared_sop_case.evaluate(report)


@pytest.mark.parametrize("entries", [
    [],
    [{"node_id": "apply_enforcement_action", "status": "completed", "result": {
        "structured_result": {"final_decision_xml": "<final_decision>Account Closure</final_decision>"},
    }}],
    [
        {"node_id": "emit_final_decision_xml", "status": "completed", "result": {
            "structured_result": {"final_decision_xml": "<final_decision>Account Closure</final_decision>"},
        }},
        {"node_id": "emit_final_decision_xml", "status": "failed", "result": None},
    ],
])
def test_agentflow_requires_latest_terminal_attempt_to_complete(prepared_sop_case, tmp_path, entries):
    report = _history_report(tmp_path, entries)
    with pytest.raises(ValueError, match="completed emit_final_decision_xml"):
        prepared_sop_case.evaluate(report)


@pytest.mark.parametrize("status", ["failed", "blocked", "needs_review"])
def test_incomplete_agentflow_is_not_scored(prepared_sop_case, tmp_path, status):
    report = _history_report(tmp_path, []).model_copy(update={"status": status})
    result = prepared_sop_case.evaluate(report)
    assert result.score == 0 and result.terminal_reason == status
    assert not result.score_components["native_evaluation_complete"]


def test_package_terminal_result_scores_with_narrative_summary(prepared_sop_case, tmp_path):
    root = Path(__file__).resolve().parents[4]
    graph = PolicyGraph.load(root / "benchmark/graph/sop_bench/referral_abuse_detection_v2/package")
    node_id = "emit_final_decision_xml"
    model = build_node_result_model(node_id, graph.output_schema(node_id))
    result = model(
        summary="The account meets the criteria for closure.",
        structured_result={"final_decision_xml": "<final_decision>Account Closure</final_decision>"},
    )
    report = _history_report(tmp_path, [{
        "node_id": node_id, "status": "completed", "result": result.model_dump(mode="json"),
    }])
    assert prepared_sop_case.evaluate(report).score == 1


def test_native_decision_reads_final_node_structured_result(tmp_path):
    benchmark = SOPBench(task_ids=("0",))
    prepared = benchmark.prepare_case(next(iter(benchmark.cases())))
    entries = [{"node_id": "emit_final_decision_xml", "status": "completed", "result": {
        "summary": "Formatted the decision.",
        "structured_result": {"final_decision_xml": "<final_decision>Account Closure</final_decision>"},
    }}]
    history = tmp_path / "node-history.json"
    history.write_text(json.dumps({"entries": entries}), encoding="utf-8")
    prepared.open()
    try:
        report = AgentReport(execution_id="graph", status="completed", artifacts={"history": str(history)})
        assert prepared.evaluate(report).score == 1
        entries[0]["result"] = {"summary": "<final_decision>Account Closure</final_decision>", "structured_result": {}}
        history.write_text(json.dumps({"entries": entries}), encoding="utf-8")
        with pytest.raises(ValueError, match="structured_result.final_decision_xml"):
            prepared.evaluate(report)
    finally:
        prepared.close()


def test_agent_failure_preserves_native_evidence_and_closes_case(monkeypatch):
    closed = []
    original = SOPPreparedCase.close

    def close(case):
        original(case)
        closed.append(case)

    monkeypatch.setattr(SOPPreparedCase, "close", close)

    class Agent:
        async def run(self, request, tools):
            tools[0].func(account_id="ACC100000")
            raise RuntimeError("Scripted failure")

    run = asyncio.run(SOPBench(task_ids=("0",)).evaluate(Agent()))
    result = run.benchmark_results[0]
    assert result.score == 0 and not result.score_components["native_evaluation_complete"]
    assert result.native_ids["index"] == 0 and result.native_ids["trial"] == 0
    assert result.diagnostics["exception_type"] == "RuntimeError"
    assert result.score_components["tool_call_count"] == result.score_components["successful_tool_calls"] == 1
    assert len(result.diagnostics["trajectory"]) == 2
    assert len(closed) == 1 and closed[0].session.closed and closed[0].manager is None


def test_import_and_native_loading_exclude_upstream_runtime_and_tau2():
    root = Path(__file__).resolve().parents[4]
    script = "from benchmark.integrations.sop_bench import SOPBench; import sys; b=SOPBench(task_ids=('0',)); p=b.prepare_case(next(iter(b.cases()))); p.open(); p.close(); assert not any(n.startswith(('amazon_sop_bench', 'tau2', 'benchmark.integrations.tau2')) for n in sys.modules)"
    result = subprocess.run([sys.executable, "-c", script], cwd=root, env={**os.environ, "PYTHONPATH": str(root / "src")}, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
