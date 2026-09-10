"""Offline tests for the shared serial evaluation loop."""

import asyncio
import pytest

from evaluator import (
    AgentReport,
    AgentRequest,
    BenchmarkResult,
    EvaluatorTool,
    PreparedCase,
    RequestDocumentSpec,
    evaluate,
)


@pytest.fixture(autouse=True)
def isolated_case_storage(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def run_eval(provider, agent):
    return asyncio.run(evaluate(provider, agent))


class FakePreparedCase(PreparedCase):
    """A small stateful prepared case with observable lifecycle."""

    def __init__(self, case_run_id: str, *, score: float = 1.0):
        self.task_id = case_run_id
        self.state = {"calls": 0}
        tools = [
            EvaluatorTool(
                name="ping",
                description="record one call",
                func=self._ping,
            )
        ]
        super().__init__(tools, text=f"do {case_run_id}")
        self._score = score
        self.closed = False
        self.evaluated_report: AgentReport | None = None

    def _ping(self) -> str:
        self.state["calls"] += 1
        return "pong"

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        self.evaluated_report = report
        return BenchmarkResult(
            execution_id=report.execution_id,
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

    def task_id(self, case):
        return self._prepared[case].task_id

    def prepare_case(self, case):
        return self._prepared[case]


class FakeAgent:
    """Baseline-compatible agent: succeeds and reports the request text."""

    def __init__(self):
        self.seen_case_ids: list[str] = []

    async def run(self, request: AgentRequest, tools) -> AgentReport:
        self.seen_case_ids.append(request.execution_id)
        return AgentReport(
            execution_id=request.execution_id,
            status="completed",
            output=request.text,
        )


def test_successful_execution_and_correlation(tmp_path):
    prepared = [FakePreparedCase("c0"), FakePreparedCase("c1")]
    agent = FakeAgent()
    run = run_eval(FakeProvider(prepared), agent)

    assert [r.execution_id for r in run.agent_reports] == agent.seen_case_ids
    assert all(not hasattr(case, "request") for case in prepared)
    assert list(tmp_path.iterdir()) == []
    assert [r.native_ids["task_id"] for r in run.benchmark_results] == ["c0", "c1"]
    for report, result in zip(run.agent_reports, run.benchmark_results):
        assert report.execution_id == result.execution_id
        assert report.status == "completed"
        assert result.score == 1.0
    assert all(case.closed for case in prepared)


def test_deterministic_ordering():
    prepared = [FakePreparedCase(f"c{i}") for i in range(5)]
    run = run_eval(FakeProvider(prepared), FakeAgent())
    assert [r.native_ids["task_id"] for r in run.benchmark_results] == [f"c{i}" for i in range(5)]


def test_repeated_cases_get_fresh_state():
    prepared = [FakePreparedCase("rep"), FakePreparedCase("rep")]
    run = run_eval(FakeProvider(prepared), FakeAgent())
    assert prepared[0] is not prepared[1]
    assert prepared[0].state == {"calls": 0}
    assert prepared[1].state == {"calls": 0}
    assert len({r.execution_id for r in run.agent_reports}) == 2
    assert [result.native_ids["task_id"] for result in run.benchmark_results] == ["rep", "rep"]


def test_concurrent_evaluations_use_uuid_suffixes_without_directories(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timezone
    from importlib import import_module
    from itertools import count
    from uuid import UUID
    import re

    evaluate_module = import_module("evaluator.evaluate")

    class FrozenClock:
        @classmethod
        def now(cls, tz):
            return datetime(2026, 9, 9, 14, 30, 12, tzinfo=timezone.utc)

    monkeypatch.setattr(evaluate_module, "datetime", FrozenClock)
    suffixes = count(1)
    monkeypatch.setattr(evaluate_module, "uuid4", lambda: UUID(f"{next(suffixes):04x}" + "0" * 28))
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(run_eval, FakeProvider([FakePreparedCase("same-task")]), FakeAgent()) for _ in range(8)]
        runs = [future.result() for future in futures]
    identities = {run.agent_reports[0].execution_id for run in runs}
    assert len(identities) == 8
    assert all(re.fullmatch(r"exec_20260909143012_[0-9a-f]{4}", identity) for identity in identities)
    assert list(tmp_path.iterdir()) == []


def test_duplicate_uuid_fragments_are_retried_within_evaluation(monkeypatch, tmp_path):
    from datetime import datetime, timezone
    from importlib import import_module
    from uuid import UUID

    evaluate_module = import_module("evaluator.evaluate")

    class FrozenClock:
        @classmethod
        def now(cls, tz):
            return datetime(2026, 9, 9, 14, 30, 12, tzinfo=timezone.utc)

    fragments = iter(["abcd", "abcd", "ef01"])
    monkeypatch.setattr(evaluate_module, "datetime", FrozenClock)
    monkeypatch.setattr(evaluate_module, "uuid4", lambda: UUID(next(fragments) + "0" * 28))
    run = run_eval(FakeProvider([FakePreparedCase("task"), FakePreparedCase("task")]), FakeAgent())
    assert [report.execution_id for report in run.agent_reports] == ["exec_20260909143012_abcd", "exec_20260909143012_ef01"]
    assert all(report.status == "completed" for report in run.agent_reports)
    assert list(tmp_path.iterdir()) == []


class RaisingPrepareProvider:
    def cases(self):
        return [0, 1, 2]

    def task_id(self, case):
        return f"source-row-{case}"

    def prepare_case(self, case):
        raise RuntimeError("prepare boom")


def test_preparation_failure_recorded(tmp_path):
    run = run_eval(RaisingPrepareProvider(), FakeAgent())
    expected_ids = [report.execution_id for report in run.agent_reports]
    assert all(identity.startswith("exec_") for identity in expected_ids)
    assert [result.native_ids["task_id"] for result in run.benchmark_results] == [f"source-row-{index}" for index in range(3)]
    assert [result.execution_id for result in run.benchmark_results] == expected_ids
    assert [report.execution_id for report in run.agent_reports] == expected_ids
    for result in run.benchmark_results:
        assert result.score == 0.0
        assert result.terminal_reason == "preparation_error"
    for report in run.agent_reports:
        assert report.diagnostics["phase"] == "preparation"
    assert list(tmp_path.iterdir()) == []


class RaisingAgent:
    async def run(self, request, tools):
        raise RuntimeError("agent boom")


def test_agent_failure_recorded_and_case_closed():
    prepared = [FakePreparedCase("c0")]
    run = run_eval(FakeProvider(prepared), RaisingAgent())
    assert run.benchmark_results[0].terminal_reason == "agent_error"
    assert run.agent_reports[0].status == "failed"
    assert prepared[0].closed is True


def test_returned_failure_preserves_report_skips_scoring_and_continues():
    failed = AgentReport(
        execution_id="c0",
        status="failed",
        history=({"type": "human", "data": {"content": "Partial conversation"}},),
        diagnostics={"phase": "agent", "error": "RuntimeError: model unavailable"},
    )

    class ReportingAgent(FakeAgent):
        async def run(self, request, tools):
            if request.task_id == "c0":
                return failed.model_copy(update={"execution_id": request.execution_id})
            return await super().run(request, tools)

    prepared = [FakePreparedCase("c0"), FakePreparedCase("c1")]
    run = run_eval(FakeProvider(prepared), ReportingAgent())
    assert run.agent_reports[0].history == failed.history
    assert run.agent_reports[0].execution_id == run.benchmark_results[0].execution_id
    assert run.benchmark_results[0].score == 0.0
    assert run.benchmark_results[0].terminal_reason == "agent_error"
    assert run.benchmark_results[0].diagnostics == failed.diagnostics
    assert prepared[0].evaluated_report is None
    assert run.benchmark_results[1].score == 1.0
    assert prepared[1].evaluated_report is run.agent_reports[1]
    assert all(case.closed for case in prepared)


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
    assert run_a.benchmark_results[0].native_ids == run_b.benchmark_results[0].native_ids
    assert prepared_a[0].evaluated_report is not None
    assert prepared_b[0].evaluated_report is not None


@pytest.mark.parametrize("task_id", [None, "", "   "])
def test_missing_task_identity_fails_before_preparation(task_id, tmp_path):
    class Provider:
        def cases(self):
            return [object()]

        def task_id(self, case):
            return task_id

        def prepare_case(self, case):
            raise AssertionError("Invalid task identity must fail before preparation")

    with pytest.raises(ValueError, match="task_id"):
        run_eval(Provider(), FakeAgent())
    assert not (tmp_path / "runtime").exists()


@pytest.mark.parametrize("fields", [{}, {"task_id": None}, {"task_id": ""}, {"task_id": " \t "}])
def test_request_requires_explicit_task_identity(fields):
    with pytest.raises(ValueError, match="task_id"):
        AgentRequest(execution_id="exec_fixture", **fields)


def test_invalid_prepared_inputs_are_recorded_and_closed():
    prepared = FakePreparedCase("source-task")
    prepared.text = None
    agent = FakeAgent()
    run = run_eval(FakeProvider([prepared]), agent)
    assert run.benchmark_results[0].terminal_reason == "preparation_error"
    assert not agent.seen_case_ids
    assert prepared.closed


def test_evaluator_constructs_request_without_mutating_prepared_inputs():
    prepared = FakePreparedCase("source-task")
    prepared.documents = (RequestDocumentSpec(name="note.txt", media_type="text/plain", content=b"note"),)

    class CheckingAgent(FakeAgent):
        async def run(self, request, tools):
            assert request.task_id == "source-task"
            assert request.text == prepared.text
            assert request.documents == prepared.documents
            assert tools is prepared.tools
            return await super().run(request, tools)

    agent = CheckingAgent()
    run_eval(FakeProvider([prepared]), agent)
    assert len(agent.seen_case_ids) == 1
    assert not hasattr(prepared, "execution_id")
    assert not hasattr(prepared, "request")


@pytest.mark.parametrize("boundary", ["agent", "evaluation"])
def test_mismatched_execution_identity_is_recorded_as_failure(boundary):
    class WrongAgent(FakeAgent):
        async def run(self, request, tools):
            return AgentReport(execution_id="wrong", status="completed")

    class WrongScore(FakePreparedCase):
        def evaluate(self, report):
            return BenchmarkResult(execution_id="wrong", score=1.0)

    case = WrongScore("task") if boundary == "evaluation" else FakePreparedCase("task")
    agent = WrongAgent() if boundary == "agent" else FakeAgent()
    run = run_eval(FakeProvider([case]), agent)
    assert run.benchmark_results[0].terminal_reason == f"{boundary}_error"
    assert run.agent_reports[0].execution_id == run.benchmark_results[0].execution_id
    assert run.agent_reports[0].execution_id != "wrong"
    assert case.closed
