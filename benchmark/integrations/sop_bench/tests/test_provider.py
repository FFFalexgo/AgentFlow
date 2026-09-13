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


@pytest.mark.parametrize("output,score", [
    ("<final_decision>Account Closure</final_decision>", 1),
    ('{"final_decision": "account_closure"}', 1),
    ("<final_decision>No Action</final_decision>", 0),
    ("", 0),
])
def test_shared_execution_native_decision_and_saved_evidence(tmp_path, output, score):
    class Agent:
        async def run(self, request, tools):
            assert "ACC100000" in request.text
            tools[0].func(account_id="ACC100000")
            tools[0].func(account_id="missing")
            return AgentReport(execution_id=request.execution_id, status="completed", output=output)

    run = asyncio.run(SOPBench(task_ids=("0",)).evaluate(Agent()))
    result = run.benchmark_results[0]
    assert result.score == score and result.score_components["native_evaluation_complete"]
    assert result.score_components["tool_call_count"] == 2
    assert result.score_components["tool_accuracy"] == 0.5
    assert result.native_ids["account_id"] == "ACC100000" and result.native_ids["index"] == 0
    rows = save_run_results(run, tmp_path, {"source": "offline"})
    saved = json.loads(Path(rows[0]["result"]).read_text())
    assert saved["score"] == score
    assert "expected_output" not in saved["diagnostics"]["evaluation"]
    assert len(saved["diagnostics"]["evaluation"]["trajectory"]) == 4


def test_agentflow_uses_final_completed_summary_not_memory(tmp_path):
    benchmark = SOPBench(task_ids=("0",))
    prepared = benchmark.prepare_case(next(iter(benchmark.cases())))
    history = tmp_path / "history.json"
    history.write_text(json.dumps({"entries": [
        {"status": "completed", "result": {"summary": "No Action"}},
        {"status": "completed", "result": {"summary": "<final_decision>Account Closure</final_decision>"}},
        {"status": "failed", "result": {"summary": "No Action"}},
    ]}))
    memory = tmp_path / "memory.md"
    memory.write_text("<final_decision>No Action</final_decision>")
    prepared.open()
    try:
        report = AgentReport(execution_id="graph", status="completed", artifacts={"history": str(history), "memory": str(memory)})
        assert prepared.evaluate(report).score == 1
        assert prepared.evaluate(report.model_copy(update={"status": "blocked"})).score == 0
        assert prepared.evaluate(report.model_copy(update={"artifacts": {"memory": str(memory)}})).score == 0
    finally:
        prepared.close()


@pytest.mark.parametrize("phase", ["open", "agent", "evaluate"])
def test_failures_preserve_identity_and_close_case(monkeypatch, phase):
    closed = []
    original = SOPPreparedCase.close

    def close(case):
        original(case)
        closed.append(case)

    def fail(*args):
        raise RuntimeError("Scripted failure")

    monkeypatch.setattr(SOPPreparedCase, "close", close)
    if phase != "agent":
        monkeypatch.setattr(SOPPreparedCase, phase, fail)

    class Agent:
        async def run(self, request, tools):
            tools[0].func(account_id="ACC100000")
            if phase == "agent":
                fail()
            return AgentReport(execution_id=request.execution_id, status="completed", output="Account Closure")

    run = asyncio.run(SOPBench(task_ids=("0",)).evaluate(Agent()))
    result = run.benchmark_results[0]
    assert result.score == 0 and not result.score_components["native_evaluation_complete"]
    assert result.native_ids["index"] == 0 and result.native_ids["trial"] == 0
    assert result.diagnostics["exception_type"] == "RuntimeError"
    assert result.score_components["tool_call_count"] == (0 if phase == "open" else 1)
    assert len(closed) == 1 and closed[0].session.closed and closed[0].manager is None


def test_import_and_native_loading_exclude_upstream_runtime_and_tau2():
    root = Path(__file__).resolve().parents[4]
    script = "from benchmark.integrations.sop_bench import SOPBench; import sys; b=SOPBench(task_ids=('0',)); p=b.prepare_case(next(iter(b.cases()))); p.open(); p.close(); assert not any(n.startswith(('amazon_sop_bench', 'tau2', 'benchmark.integrations.tau2')) for n in sys.modules)"
    result = subprocess.run([sys.executable, "-c", script], cwd=root, env={**os.environ, "PYTHONPATH": str(root / "src")}, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
