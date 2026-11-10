"""Shared result and summary output for any benchmark."""

import base64
import json
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any
from urllib.parse import quote

from evaluator.contracts import BenchmarkRun


DEFAULT_RESULTS_ROOT = Path("benchmark/results")


def _json_default(value: Any) -> str:
    """Encode raw bytes (e.g. model reasoning signatures in history) as base64; reject other types."""
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def create_eval_run_dir(
    policy_id: str,
    *,
    results_root: str | Path = DEFAULT_RESULTS_ROOT,
    eval_run_id: str | None = None,
) -> Path:
    """Reserve a new run directory and create its empty cases subdirectory.

    Validate policy_id and eval_run_id as portable single directory names, resolve results_root, and create missing parents. Without an explicit run ID, use the current UTC timestamp and a sequence starting at 0001, advancing past existing names. An explicit run ID is never changed or reused.

    Args:
        policy_id: Directory name grouping runs for the same policy.
        results_root: Parent directory for policy groups; relative paths resolve from the current working directory.
        eval_run_id: Optional exact run directory name. Omit it to allocate a timestamp-and-sequence name.

    Returns:
        The absolute path results_root/policy_id/eval_run_id, containing an empty cases directory.

    Raises:
        ValueError: A policy or run ID is not a portable directory name.
        FileExistsError: The explicitly requested run path already exists.
        OSError: A directory cannot be created. Directories already created are not rolled back.
    """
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
    """Write paired agent and benchmark records, then save their summary.

    Resolve output_dir and create one new case directory per report/result pair. Indexed results use task_<index>; if any indexed result has a nonzero trial, all indexed results use task_<index>/trial_<trial>. An omitted trial defaults to zero for indexed results. Results without an index use execution_<escaped execution_id>, preserving a missing index or trial as JSON null. Supplied indices and trials must be nonnegative integers; other native identifiers remain metadata.

    Each result.json contains provenance, identity, scores, output, history, artifact references, and diagnostics. Record fields take precedence over conflicting provenance keys. Use in-memory history when nonempty, otherwise read the referenced history JSON; obtain output through AgentReport.read_output(). Artifact references are retained without copying the referenced files.

    Reject an existing case directory. After all case records are written, create or replace summary.json, including an empty summary for an empty run. Validation and writes happen incrementally; a failure can leave earlier records or a newly created directory on disk.

    Args:
        run: Ordered agent reports and benchmark results, paired by position with matching execution IDs.
        output_dir: Directory for new case subdirectories and summary.json; it may already contain unrelated files.
        provenance: JSON-serializable run settings and source metadata copied into every case record and summary entry.

    Returns:
        Summary entries in case order, excluding history, output, and artifacts and adding the absolute result.json path under result. Scores are preserved without recalculation.

    Raises:
        ValueError: Pair counts or execution IDs differ, or a supplied index or trial is invalid.
        FileExistsError: A destination case directory already exists.
        json.JSONDecodeError: Referenced history is not valid JSON.
        TypeError: A record contains a value that cannot be serialized as JSON.
        OSError: A referenced artifact cannot be read or an output directory or file cannot be written.
    """
    output_dir = output_dir.resolve()
    repeated = any(
        result.native_ids.get("index") is not None and result.native_ids.get("trial", 0) != 0
        for result in run.benchmark_results
    )
    summary = []
    for report, score in zip(run.agent_reports, run.benchmark_results, strict=True):
        if report.execution_id != score.execution_id:
            raise ValueError("Agent report and benchmark result execution IDs must match.")
        index = score.native_ids.get("index")
        trial = score.native_ids.get("trial", 0 if index is not None else None)
        if index is not None and (type(index) is not int or index < 0):
            raise ValueError("A supplied source index must be a nonnegative integer.")
        if (index is not None or trial is not None) and (type(trial) is not int or trial < 0):
            raise ValueError("Result trial must be a nonnegative integer.")
        if index is None:
            name = quote(score.execution_id, safe="").replace(".", "%2E")
            case_dir = output_dir / f"execution_{name}"
        else:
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
            "agent_record": (
                report.agent_record.model_dump(mode="json", exclude_none=True)
                if report.agent_record is not None else None
            ),
            "usage": report.usage,
        }
        result_path = case_dir / "result.json"
        result_path.write_text(json.dumps(record, indent=2, default=_json_default) + "\n", encoding="utf-8")
        summary.append({
            key: value for key, value in record.items()
            if key not in {"history", "output", "artifacts"}
        } | {"result": str(result_path)})
    save_summary(summary, output_dir)
    return summary


def save_summary(records: Sequence[Mapping[str, Any]], output_dir: Path) -> Path:
    """Write summary entries as a JSON list, replacing any existing summary.

    Create missing output directories and preserve entry order and contents. This function does not load case records, validate their paths, or recalculate scores.

    Args:
        records: JSON-serializable summary entries for one group or a combined experiment.
        output_dir: Directory in which to write summary.json.

    Returns:
        The summary.json path, retaining the supplied directory's relative or absolute form.

    Raises:
        TypeError: An entry contains a value that cannot be serialized as JSON.
        OSError: The output directory cannot be created or the summary cannot be written.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "summary.json"
    path.write_text(json.dumps(list(records), indent=2) + "\n", encoding="utf-8")
    return path
