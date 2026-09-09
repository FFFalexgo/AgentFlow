"""Shared serial evaluation loop for the benchmark bridge.

Enumerates native cases in provider order, prepares one isolated case at a time,
runs the configured agent, evaluates through the prepared case, and always
closes the case. Preparation, agent, evaluation, and cleanup failures are
recorded distinctly, and a cleanup failure never replaces the primary failure.
Preparation failures without native IDs use `unprepared:<case index>`.
"""

from collections.abc import Iterable
from typing import Any

from evaluator.contracts import (
    Agent,
    AgentReport,
    Benchmark,
    BenchmarkResult,
    BenchmarkRun,
)


def _failure_result(run_id: str, phase: str, error: Exception) -> BenchmarkResult:
    return BenchmarkResult(
        run_id=run_id,
        score=0.0,
        terminal_reason=f"{phase}_error",
        diagnostics={"phase": phase, "error": f"{type(error).__name__}: {error}"},
    )


def _failure_report(run_id: str, phase: str, error: Exception) -> AgentReport:
    return AgentReport(
        run_id=run_id,
        status="failed",
        diagnostics={"phase": phase, "error": f"{type(error).__name__}: {error}"},
    )


def _record_cleanup_failure(
    results: list[BenchmarkResult],
    run_id: str,
    error: Exception,
) -> None:
    """Attach a cleanup failure to the case result without losing the primary."""

    detail = f"{type(error).__name__}: {error}"
    if results and results[-1].run_id == run_id:
        primary = results[-1]
        results[-1] = primary.model_copy(
            update={"diagnostics": {**primary.diagnostics, "cleanup_error": detail}}
        )
    else:
        # No primary result to annotate; surface the cleanup failure on its own.
        results.append(_failure_result(run_id, "cleanup", error))


async def evaluate(benchmark: Benchmark, agent: Agent) -> BenchmarkRun:
    """Run every native case serially and return correlated records."""

    reports: list[AgentReport] = []
    results: list[BenchmarkResult] = []

    cases: Iterable[Any] = benchmark.cases()
    for index, case in enumerate(cases):
        try:
            prepared = benchmark.prepare_case(case)
        except Exception as error:
            run_id = getattr(case, "run_id", None) or f"unprepared:{index}"
            reports.append(_failure_report(run_id, "preparation", error))
            results.append(_failure_result(run_id, "preparation", error))
            continue

        run_id = prepared.request.run_id
        try:
            try:
                report = await agent.run(prepared.request, prepared.tools)
            except Exception as error:
                reports.append(_failure_report(run_id, "agent", error))
                results.append(_failure_result(run_id, "agent", error))
                continue

            reports.append(report)
            if report.status == "failed":
                results.append(BenchmarkResult(
                    run_id=run_id,
                    score=0.0,
                    terminal_reason="agent_error",
                    diagnostics={**report.diagnostics, "phase": "agent"},
                ))
                continue
            try:
                results.append(prepared.evaluate(report))
            except Exception as error:
                results.append(_failure_result(run_id, "evaluation", error))
        finally:
            try:
                prepared.close()
            except Exception as error:  # cleanup must not mask the primary outcome
                _record_cleanup_failure(results, run_id, error)

    return BenchmarkRun(
        benchmark_results=tuple(results),
        agent_reports=tuple(reports),
    )
