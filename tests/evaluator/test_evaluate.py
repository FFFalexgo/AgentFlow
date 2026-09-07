"""Offline tests for the shared serial evaluation loop."""

import asyncio

from evaluator import (
    AgentReport,
    AgentRequest,
    BenchmarkResult,
    EvaluatorTool,
    evaluate,
)


def run_eval(provider, agent):
    return asyncio.run(evaluate(provider, agent))


class FakePreparedCase:
    """A small stateful prepared case with observable lifecycle."""

    def __init__(self, case_run_id: str, *, score: float = 1.0):
        self.request = AgentRequest(run_id=case_run_id, text=f"do {case_run_id}")
        self.state = {"calls": 0}
        self.tools = [
            EvaluatorTool(
                name="ping",
                description="record one call",
                func=self._ping,
            )
        ]
        self._score = score
        self.closed = False
        self.evaluated_report: AgentReport | None = None

    def _ping(self) -> str:
        self.state["calls"] += 1
        return "pong"

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        self.evaluated_report = report
        return BenchmarkResult(
            run_id=report.run_id,
            score=self._score,
            score_components={"env": self._score},
        )

    def close(self) -> None:
        self.closed = True


class FakeProvider:
    def __init__(self, prepared_cases: list[FakePreparedCase]):
        self._prepared = prepared_cases

    def cases(self):
        return list(range(len(self._prepared)))

    def prepare_case(self, case):
        return self._prepared[case]


class FakeAgent:
    """Baseline-compatible agent: succeeds and reports the request text."""

    def __init__(self):
        self.seen_case_ids: list[str] = []

    async def run(self, request: AgentRequest, tools) -> AgentReport:
        self.seen_case_ids.append(request.run_id)
        return AgentReport(
            run_id=request.run_id,
            status="completed",
            output=request.text,
        )


def test_successful_execution_and_correlation():
    prepared = [FakePreparedCase("c0"), FakePreparedCase("c1")]
    run = run_eval(FakeProvider(prepared), FakeAgent())

    assert [r.run_id for r in run.agent_reports] == ["c0", "c1"]
    assert [r.run_id for r in run.benchmark_results] == ["c0", "c1"]
    for report, result in zip(run.agent_reports, run.benchmark_results):
        assert report.run_id == result.run_id
        assert report.status == "completed"
        assert result.score == 1.0
    assert all(case.closed for case in prepared)


def test_deterministic_ordering():
    prepared = [FakePreparedCase(f"c{i}") for i in range(5)]
    run = run_eval(FakeProvider(prepared), FakeAgent())
    assert [r.run_id for r in run.benchmark_results] == [f"c{i}" for i in range(5)]


def test_repeated_cases_get_fresh_state():
    # Same logical task repeated as two native cases with distinct ids.
    prepared = [FakePreparedCase("rep#0"), FakePreparedCase("rep#1")]
    run = run_eval(FakeProvider(prepared), FakeAgent())
    assert prepared[0] is not prepared[1]
    assert prepared[0].state == {"calls": 0}
    assert prepared[1].state == {"calls": 0}
    assert {r.run_id for r in run.agent_reports} == {"rep#0", "rep#1"}


class RaisingPrepareProvider:
    def cases(self):
        return [0]

    def prepare_case(self, case):
        raise RuntimeError("prepare boom")


def test_preparation_failure_recorded():
    run = run_eval(RaisingPrepareProvider(), FakeAgent())
    assert len(run.benchmark_results) == 1
    result = run.benchmark_results[0]
    assert result.score == 0.0
    assert result.terminal_reason == "preparation_error"
    assert run.agent_reports[0].diagnostics["phase"] == "preparation"


class RaisingAgent:
    async def run(self, request, tools):
        raise RuntimeError("agent boom")


def test_agent_failure_recorded_and_case_closed():
    prepared = [FakePreparedCase("c0")]
    run = run_eval(FakeProvider(prepared), RaisingAgent())
    assert run.benchmark_results[0].terminal_reason == "agent_error"
    assert run.agent_reports[0].status == "failed"
    assert prepared[0].closed is True


class EvalRaisingCase(FakePreparedCase):
    def evaluate(self, report):
        raise RuntimeError("eval boom")


def test_evaluation_failure_recorded():
    prepared = [EvalRaisingCase("c0")]
    run = run_eval(FakeProvider(prepared), FakeAgent())
    assert run.benchmark_results[0].terminal_reason == "evaluation_error"
    assert prepared[0].closed is True


class CleanupRaisingCase(FakePreparedCase):
    def close(self):
        raise RuntimeError("close boom")


def test_cleanup_failure_preserves_primary_result():
    prepared = [CleanupRaisingCase("c0")]
    run = run_eval(FakeProvider(prepared), FakeAgent())
    result = run.benchmark_results[0]
    assert result.score == 1.0  # primary success preserved
    assert "close boom" in result.diagnostics["cleanup_error"]


def test_baseline_uses_same_prepared_path():
    prepared_a = [FakePreparedCase("c0")]
    prepared_b = [FakePreparedCase("c0")]
    run_a = run_eval(FakeProvider(prepared_a), FakeAgent())
    run_b = run_eval(FakeProvider(prepared_b), FakeAgent())
    assert run_a.benchmark_results[0].run_id == run_b.benchmark_results[0].run_id
    assert prepared_a[0].evaluated_report is not None
    assert prepared_b[0].evaluated_report is not None
