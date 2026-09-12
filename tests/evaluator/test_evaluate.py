"""Offline tests for the shared serial evaluation loop."""

import asyncio
import pytest

from evaluator import (
    AgentReport,
    AgentRequest,
    Benchmark,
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
    """Expose visible inputs and record scoring and cleanup."""

    def __init__(self, task_id: str):
        self.task_id = task_id
        super().__init__(
            [EvaluatorTool(name="ping", description="Ping.", func=lambda: "pong")],
            text=f"do {task_id}",
        )
        self.closed = False
        self.evaluated_report: AgentReport | None = None

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        self.evaluated_report = report
        return BenchmarkResult(execution_id=report.execution_id, score=1.0)

    def close(self) -> None:
        self.closed = True


class FakeProvider(Benchmark):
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


@pytest.mark.parametrize("failure", [
    "none", "preparation", "opening", "agent", "returned_failure", "evaluation",
    "finalization", "cleanup", "agent_and_finalization", "agent_and_cleanup",
])
def test_shared_lifecycle_preserves_generic_identity_and_finalizes_once(failure, tmp_path):
    events = []
    failed_report = AgentReport(
        execution_id="pending", status="failed",
        history=({"type": "human", "data": {"content": "Partial conversation"}},),
        diagnostics={"phase": "agent", "exception_type": "RuntimeError"},
    )
    identities = [{"suite": "synthetic", "example": str(i), "labels": {"source": "original"}} for i in range(2)]

    class Case(FakePreparedCase):
        def open(self):
            events.append((self.task_id, "open"))
            self.text = "Opened " + self.task_id
            if self.task_id == "c0" and failure == "opening":
                raise RuntimeError("private opening details")

        def evaluate(self, report):
            if self.task_id == "c0" and failure == "evaluation":
                raise RuntimeError("private scoring details")
            return super().evaluate(report)

        def close(self):
            events.append((self.task_id, "close"))
            super().close()
            if self.task_id == "c0" and failure in {"cleanup", "agent_and_cleanup"}:
                raise RuntimeError("private cleanup details")

    class Provider(FakeProvider):
        def native_ids(self, case):
            return identities[case]

        def prepare_case(self, case):
            identities[case]["labels"]["source"] = "changed during preparation"
            if case == 0 and failure == "preparation":
                raise RuntimeError("private preparation details")
            return super().prepare_case(case)

        def finalize_result(self, case, prepared, result):
            events.append((f"c{case}", "finalize"))
            assert result.native_ids["labels"] == {"source": "original"}
            assert prepared is None or not prepared.closed
            if case == 0 and failure in {"finalization", "agent_and_finalization"}:
                raise RuntimeError("private finalization details")
            return result.model_copy(update={"diagnostics": {**result.diagnostics, "state_available": prepared is not None}})

    class Agent(FakeAgent):
        async def run(self, request, tools):
            assert request.text == "Opened " + request.task_id
            if request.task_id == "c0":
                if failure in {"agent", "agent_and_finalization", "agent_and_cleanup"}:
                    raise RuntimeError("private agent details")
                if failure == "returned_failure":
                    return failed_report.model_copy(update={"execution_id": request.execution_id})
            return await super().run(request, tools)

    cases = [Case("c0"), Case("c1")]
    run = run_eval(Provider(cases), Agent())
    assert len(run.agent_reports) == len(run.benchmark_results) == 2
    for i, (report, result) in enumerate(zip(run.agent_reports, run.benchmark_results)):
        assert report.execution_id == result.execution_id
        assert result.native_ids == {"task_id": f"c{i}", "suite": "synthetic", "example": str(i), "labels": {"source": "original"}}
        assert events.count((f"c{i}", "finalize")) == 1
        assert events.count((f"c{i}", "close")) == (0 if i == 0 and failure == "preparation" else 1)
    first = run.benchmark_results[0]
    phase = "preparation" if failure == "opening" else "agent" if failure.startswith("agent") or failure == "returned_failure" else failure
    primary_failure = phase in {"preparation", "agent", "evaluation"}
    assert first.score == (0 if primary_failure else 1)
    assert run.agent_reports[0].status == ("failed" if phase in {"preparation", "agent"} else "completed")
    assert first.terminal_reason == (phase + "_error" if primary_failure else "")
    for secondary in ("finalization", "cleanup"):
        if secondary in failure:
            assert first.diagnostics[secondary + "_error"] == {"exception_type": "RuntimeError"}
    assert "private" not in run.model_dump_json()
    assert run.benchmark_results[1].score == 1
    assert cases[1].evaluated_report is run.agent_reports[1]
    if failure == "returned_failure":
        assert cases[0].evaluated_report is None
        assert run.agent_reports[0].history == failed_report.history
        assert run.agent_reports[0].diagnostics == failed_report.diagnostics
        assert first.diagnostics["exception_type"] == "RuntimeError"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("where", ["scoring", "finalization", "nested_finalization"])
def test_native_identity_conflicts_cannot_replace_captured_values(where):
    class Case(FakePreparedCase):
        def evaluate(self, report):
            result = super().evaluate(report)
            return result.model_copy(update={"native_ids": {"example": "wrong"}}) if where == "scoring" else result

    class Provider(FakeProvider):
        def native_ids(self, case):
            return {"example": "original", "labels": {"source": "original"}}

        def finalize_result(self, case, prepared, result):
            if where == "nested_finalization":
                result.native_ids["labels"]["source"] = "changed"
            return result.model_copy(update={"native_ids": {"example": "wrong"}}) if where == "finalization" else result

    run = run_eval(Provider([Case("c0")]), FakeAgent())
    result = run.benchmark_results[0]
    assert result.native_ids["example"] == "original"
    assert result.native_ids["labels"] == {"source": "original"}
    if where == "scoring":
        assert result.terminal_reason == "evaluation_error"
    else:
        assert result.diagnostics["finalization_error"] == {"exception_type": "ValueError"}


@pytest.mark.parametrize("cleanup_fails", [False, True])
@pytest.mark.parametrize("phase", ["opening", "finalization"])
def test_interruption_closes_once_and_retains_secondary_diagnostic(cleanup_fails, phase):
    closed = []
    cancellation = asyncio.CancelledError()

    class Case(FakePreparedCase):
        def open(self):
            if phase == "opening":
                raise cancellation

        def close(self):
            closed.append(self)
            if cleanup_fails:
                raise RuntimeError("cleanup failed")

    class Provider(FakeProvider):
        def finalize_result(self, case, prepared, result):
            raise cancellation

    case = Case("c0")
    with pytest.raises(asyncio.CancelledError) as caught:
        run_eval(Provider([case]), FakeAgent())
    assert caught.value is cancellation
    assert getattr(caught.value, "__notes__", []) == (["cleanup_error: RuntimeError"] if cleanup_fails else [])
    assert closed == [case]


def test_execution_ids_are_unique_without_creating_directories(tmp_path, monkeypatch):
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

    fragments = iter(["abcd", "abcd", "ef01"])
    monkeypatch.setattr(evaluate_module, "uuid4", lambda: UUID(next(fragments) + "0" * 28))
    repeated = run_eval(FakeProvider([FakePreparedCase("task"), FakePreparedCase("task")]), FakeAgent())
    assert [report.execution_id for report in repeated.agent_reports] == ["exec_20260909143012_abcd", "exec_20260909143012_ef01"]
    assert [result.native_ids["task_id"] for result in repeated.benchmark_results] == ["task", "task"]
    assert list(tmp_path.iterdir()) == []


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
