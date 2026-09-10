"""Shared result and summary output for any benchmark."""

import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any

from evaluator.contracts import BenchmarkRun


DEFAULT_RESULTS_ROOT = Path("benchmark/results")


def create_eval_run_dir(
    policy_id: str,
    *,
    results_root: str | Path = DEFAULT_RESULTS_ROOT,
    eval_run_id: str | None = None,
) -> Path:
    """Validate and reserve a run directory with an empty cases subtree."""
    timestamp = datetime.now(timezone.utc).strftime("eval_%Y%m%d_%H%M%S")
    sequence = 1
    candidate_id = eval_run_id if eval_run_id is not None else f"{timestamp}_{sequence:04d}"
    for label, value in (("policy_id", policy_id), ("eval_run_id", candidate_id)):
        if (
            not value
            or value in {".", ".."}
            or value.endswith((".", " "))
            or any(character in '<>:"/\\|?*' or ord(character) < 32 for character in value)
            or PureWindowsPath(value).is_reserved()
        ):
            raise ValueError(f"{label} must be a plain, portable directory name.")
    output = Path(results_root).resolve() / policy_id / candidate_id
    output.parent.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            output.mkdir()
        except FileExistsError:
            if eval_run_id is not None:
                raise
            sequence += 1
            output = output.with_name(f"{timestamp}_{sequence:04d}")
            continue
        (output / "cases").mkdir()
        return output


def save_run_results(
    run: BenchmarkRun,
    output_dir: Path,
    provenance: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Write shared case records and a summary without benchmark-specific imports.

    Each result supplies its source case index in ``native_ids['index']``.
    ``native_ids['trial']`` defaults to zero for benchmarks without repeats.
    Other native identifiers are retained without interpretation.
    """
    output_dir = output_dir.resolve()
    repeated = any(result.native_ids.get("trial", 0) != 0 for result in run.benchmark_results)
    summary = []
    for report, score in zip(run.agent_reports, run.benchmark_results, strict=True):
        index = score.native_ids.get("index")
        trial = score.native_ids.get("trial", 0)
        if type(index) is not int or index < 0:
            raise ValueError("Saving a result requires a nonnegative source index in native_ids.")
        if type(trial) is not int or trial < 0:
            raise ValueError("Result trial must be a nonnegative integer.")
        case_dir = output_dir / f"task_{index}"
        if repeated:
            case_dir /= f"trial_{trial}"
        case_dir.mkdir(parents=True, exist_ok=False)
        history = list(report.history)
        if not history and report.artifacts.get("history"):
            history = json.loads(Path(report.artifacts["history"]).read_text(encoding="utf-8"))
        record = {
            **provenance,
            "index": index,
            "trial": trial,
            "execution_id": report.execution_id,
            "native_ids": dict(score.native_ids),
            "status": report.status,
            "score": score.score,
            "score_components": dict(score.score_components),
            "terminal_reason": score.terminal_reason,
            "output": report.read_output(),
            "history": history,
            "artifacts": dict(report.artifacts),
            "diagnostics": {
                "agent": dict(report.diagnostics),
                "evaluation": dict(score.diagnostics),
            },
        }
        result_path = case_dir / "result.json"
        result_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        summary.append({
            key: value for key, value in record.items()
            if key not in {"history", "output", "artifacts"}
        } | {"result": str(result_path)})
    save_summary(summary, output_dir)
    return summary


def save_summary(records: Sequence[Mapping[str, Any]], output_dir: Path) -> Path:
    """Save the shared summary format for a group or a combined experiment."""
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "summary.json"
    path.write_text(json.dumps(list(records), indent=2) + "\n", encoding="utf-8")
    return path
