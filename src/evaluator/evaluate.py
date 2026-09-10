"""Shared serial evaluation loop for the benchmark bridge.

Enumerates native cases in provider order, prepares one isolated case at a time,
runs the configured agent, evaluates through the prepared case, and always
closes the case. Preparation, agent, evaluation, and cleanup failures are
recorded distinctly, and a cleanup failure never replaces the primary failure.
Attempt IDs are allocated in memory before preparation; persistence belongs to callers.
"""

from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from evaluator.contracts import (
    Agent,
    AgentReport,
    AgentRequest,
    Benchmark,
    BenchmarkResult,
    BenchmarkRun,
)


def _failure_result(execution_id: str, phase: str, error: Exception) -> BenchmarkResult:
    return BenchmarkResult(
        execution_id=execution_id,
        score=0.0,
        terminal_reason=f"{phase}_error",
        diagnostics={"phase": phase, "error": f"{type(error).__name__}: {error}"},
    )


def _failure_report(execution_id: str, phase: str, error: Exception) -> AgentReport:
    return AgentReport(
        execution_id=execution_id,
        status="failed",
        diagnostics={"phase": phase, "error": f"{type(error).__name__}: {error}"},
    )


def _record_cleanup_failure(
    results: list[BenchmarkResult],
    execution_id: str,
    error: Exception,
) -> None:
    """Attach a cleanup failure to the case result without losing the primary."""

    detail = f"{type(error).__name__}: {error}"
    if results and results[-1].execution_id == execution_id:
        primary = results[-1]
        results[-1] = primary.model_copy(
            update={"diagnostics": {**primary.diagnostics, "cleanup_error": detail}}
        )
    else:
        # No primary result to annotate; surface the cleanup failure on its own.
        results.append(_failure_result(execution_id, "cleanup", error))


async def evaluate(benchmark: Benchmark, agent: Agent) -> BenchmarkRun:
    """Run every native case serially and return correlated records."""

    reports: list[AgentReport] = []
    results: list[BenchmarkResult] = []
    execution_ids: set[str] = set()

    cases: Iterable[Any] = benchmark.cases()
    for case in cases:
        task_id = benchmark.task_id(case)
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("The benchmark must supply a nonempty task_id.")
        while True:
            execution_id = f"exec_{datetime.now(timezone.utc):%Y%m%d%H%M%S}_{uuid4().hex[:4]}"
            if execution_id not in execution_ids:
                execution_ids.add(execution_id)
                break
        prepared = None
        phase = "preparation"
        try:
            prepared = benchmark.prepare_case(case)
            request = AgentRequest(
                execution_id=execution_id,
                task_id=task_id,
                text=prepared.text,
                documents=prepared.documents,
            )
            phase = "agent"
            report = await agent.run(request, prepared.tools)
            if report.execution_id != execution_id:
                raise ValueError("Agent report execution_id does not match the request.")
            reports.append(report)
            if report.status == "failed":
                results.append(BenchmarkResult(
                    execution_id=execution_id,
                    score=0.0,
                    terminal_reason="agent_error",
                    diagnostics={**report.diagnostics, "phase": "agent"},
                ))
                continue
            phase = "evaluation"
            result = prepared.evaluate(report)
            if result.execution_id != execution_id:
                raise ValueError("Benchmark result execution_id does not match the request.")
            if result.native_ids.get("task_id", task_id) != task_id:
                raise ValueError("Benchmark result task_id does not match the request.")
            results.append(result)
        except Exception as error:
            if phase != "evaluation":
                reports.append(_failure_report(execution_id, phase, error))
            results.append(_failure_result(execution_id, phase, error))
        finally:
            if prepared is not None:
                try:
                    prepared.close()
                except Exception as error:
                    _record_cleanup_failure(results, execution_id, error)
            if results and results[-1].execution_id == execution_id:
                result = results[-1]
                results[-1] = result.model_copy(update={"native_ids": {**result.native_ids, "task_id": task_id}})

    return BenchmarkRun(
        benchmark_results=tuple(results),
        agent_reports=tuple(reports),
    )
