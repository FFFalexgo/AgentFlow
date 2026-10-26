"""Shared serial evaluation loop for the benchmark bridge.

Enumerate native cases in benchmark order, capture their identity, and own preparation, opening, agent execution, scoring, finalization, and cleanup. Ordinary failures become correlated records; interruptions propagate after cleanup. Attempt IDs are allocated in memory before preparation; persistence belongs to callers.
"""

from collections.abc import Iterable
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from pydantic import JsonValue, TypeAdapter

from evaluator.contracts import (
    Agent,
    AgentReport,
    AgentRequest,
    Benchmark,
    BenchmarkResult,
    BenchmarkRun,
)

_NATIVE_IDS = TypeAdapter(dict[str, JsonValue])


def _failure_result(execution_id: str, phase: str, error: Exception) -> BenchmarkResult:
    """Build a zero-score phase failure, recording the exception type without its text."""
    return BenchmarkResult(
        execution_id=execution_id,
        score=0.0,
        terminal_reason=f"{phase}_error",
        diagnostics={"phase": phase, "exception_type": type(error).__name__,
                     **({"retryable": False} if getattr(error, "retryable", True) is False else {})},
    )


def _failure_report(execution_id: str, phase: str, error: Exception) -> AgentReport:
    """Create a failed report with phase and exception type when no valid report exists."""
    return AgentReport(
        execution_id=execution_id,
        status="failed",
        diagnostics={"phase": phase, "exception_type": type(error).__name__,
                     **({"retryable": False} if getattr(error, "retryable", True) is False else {})},
    )


def _record_secondary_failure(
    result: BenchmarkResult, phase: str, error: Exception,
) -> BenchmarkResult:
    """Copy the result with a secondary failure while preserving its primary outcome.

    Add a finalization_error or cleanup_error entry to the copied diagnostics, preserving other entries, the score, and the terminal reason. Record only the exception type; raw error text may contain private benchmark or provider data. The supplied result is not modified.
    """
    return result.model_copy(update={"diagnostics": {
        **result.diagnostics,
        **({"retryable": False} if getattr(error, "retryable", True) is False else {}),
        f"{phase}_error": {"exception_type": type(error).__name__},
    }})


def _validate_result(
    result: BenchmarkResult, execution_id: str, native_ids: dict[str, JsonValue],
) -> None:
    """Reject scoring or finalization results that conflict with captured identity.

    Missing native identifiers are allowed because the loop fills them from the captured values. Additional benchmark identifiers are also allowed. This check does not modify the result or either identity mapping.

    Args:
        result: Result returned by scoring or finalization.
        execution_id: Authoritative execution ID assigned before preparation.
        native_ids: Authoritative case identifiers captured before preparation.

    Raises:
        ValueError: The execution ID differs, or a supplied native identifier conflicts with its captured value.
    """
    if result.execution_id != execution_id:
        raise ValueError("Benchmark result execution_id does not match the request.")
    for key, value in native_ids.items():
        if key in result.native_ids and result.native_ids[key] != value:
            raise ValueError(f"Benchmark result native identifier {key!r} conflicts with the case.")


async def evaluate(benchmark: Benchmark, agent: Agent) -> BenchmarkRun:
    """Run cases serially and return one report/result pair per ordinary outcome.

    Capture case identity before preparation, take ownership of each returned prepared case, and open it before constructing the agent request. Score any valid report whose status is not failed, then call benchmark.finalize_result once before closing the case once. Resources allocated by preparation before it returns remain the benchmark's cleanup responsibility.

    Ordinary preparation, opening, agent, and scoring exceptions become failure records so later cases can run. Preserve an already returned valid agent report when scoring fails. Finalization and cleanup exceptions add secondary diagnostics without replacing the primary outcome or captured identity.

    Cancellation and other interruptions propagate after cleanup without returning a partial run. If cleanup also raises an ordinary exception, attach its type as a diagnostic note to the original interruption. Exceptions from case enumeration or identity hooks propagate before the per-case lifecycle begins.

    The loop creates no files and leaves persistence to callers. Invoked agents and benchmark hooks may perform I/O or mutate their own state.

    Args:
        benchmark: Supplies ordered cases, their identities, prepared state, scoring, and optional result finalization.
        agent: Executes each request against the tools exposed by its prepared case.

    Returns:
        A BenchmarkRun with aligned report and result tuples in case order. Each pair shares an execution ID, and each result retains the captured native identifiers. An empty benchmark produces empty tuples.

    Raises:
        ValueError: A case task ID is missing or blank, or conflicts with native_ids before preparation.
        pydantic.ValidationError: Native identifiers fail JSON validation before preparation.
        asyncio.CancelledError: Execution is cancelled; cleanup is attempted before propagation.
    """

    reports: list[AgentReport] = []
    results: list[BenchmarkResult] = []
    execution_ids: set[str] = set()

    cases: Iterable[Any] = benchmark.cases()
    for case in cases:
        task_id = benchmark.task_id(case)
        if not isinstance(task_id, str) or not task_id.strip():
            raise ValueError("The benchmark must supply a nonempty task_id.")
        native_ids = _NATIVE_IDS.validate_python(dict(benchmark.native_ids(case)), strict=True)
        if native_ids.get("task_id", task_id) != task_id:
            raise ValueError("Native task_id conflicts with task_id(case).")
        native_ids["task_id"] = task_id
        while True:
            execution_id = f"exec_{datetime.now(timezone.utc):%Y%m%d%H%M%S}_{uuid4().hex[:4]}"
            if execution_id not in execution_ids:
                execution_ids.add(execution_id)
                break
        prepared = None
        report = None
        result = None
        interruption = None
        phase = "preparation"
        try:
            try:
                prepared = benchmark.prepare_case(case)
                prepared.open()
                request = AgentRequest(
                    execution_id=execution_id,
                    task_id=task_id,
                    text=prepared.text,
                    documents=prepared.documents,
                    conversation=prepared.conversation,
                    customer_turn=prepared.customer_turn,
                )
                phase = "agent"
                candidate_report = await agent.run(request, prepared.tools)
                if candidate_report.execution_id != execution_id:
                    raise ValueError("Agent report execution_id does not match the request.")
                report = candidate_report
                if report.status == "failed":
                    result = BenchmarkResult(
                        execution_id=execution_id, score=0.0,
                        terminal_reason="agent_error",
                        diagnostics={**report.diagnostics, "phase": "agent"},
                    )
                else:
                    phase = "evaluation"
                    result = prepared.evaluate(report)
                    _validate_result(result, execution_id, native_ids)
            except Exception as error:
                if report is None:
                    report = _failure_report(execution_id, phase, error)
                result = _failure_result(execution_id, phase, error)

            result = result.model_copy(update={"native_ids": deepcopy({**result.native_ids, **native_ids})})
            try:
                finalized = benchmark.finalize_result(case, prepared, result)
                _validate_result(finalized, execution_id, native_ids)
                result = finalized
            except Exception as error:
                result = _record_secondary_failure(result, "finalization", error)
        except BaseException as error:
            interruption = error
            raise
        finally:
            if prepared is not None:
                try:
                    prepared.close()
                except Exception as error:
                    if interruption is not None:
                        # No result is returned during interruption; retain the diagnostic on the exception.
                        interruption.add_note(f"cleanup_error: {type(error).__name__}")
                    elif result is not None:
                        result = _record_secondary_failure(result, "cleanup", error)
        reports.append(report)
        results.append(result.model_copy(update={"native_ids": {**result.native_ids, **native_ids}}))

    return BenchmarkRun(
        benchmark_results=tuple(results),
        agent_reports=tuple(reports),
    )
