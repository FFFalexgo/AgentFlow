"""Shared task metrics for SOP-Bench runners."""

import csv
import json
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Any, TypeVar

_Result = TypeVar("_Result")


def track_benchmark_task(
    execute: Callable[..., _Result],
) -> Callable[..., _Result]:
    """Track model usage for one agent execute call when supported."""

    @wraps(execute)
    def wrapped(
        self: Any,
        sop: str,
        task: dict[str, Any],
        tools: Any,
    ) -> _Result:
        if not callable(getattr(type(self.model), "track_task", None)):
            return execute(self, sop, task, tools)
        track_task = self.model.track_task
        with track_task(_task_key(task)):
            return execute(self, sop, task, tools)

    return wrapped


def write_benchmark_metrics(
    output_dir: Path,
    benchmark: Any,
    model: Any,
) -> dict[str, Any]:
    """Write per-task token/time metrics and an aggregate JSON summary."""

    get_metrics = getattr(model, "benchmark_task_metrics", None)
    if not callable(get_metrics):
        raise ValueError("model does not expose benchmark task metrics")
    recorded = get_metrics()
    checkpoint_metrics = _load_checkpoint_metrics(output_dir)
    tool_calls = _load_tool_call_counts(output_dir)
    rows: list[dict[str, Any]] = []
    for task in benchmark.tasks:
        task_key = _task_key(task.inputs)
        metrics = recorded.get(task_key) or checkpoint_metrics.get(task_key)
        if metrics is None:
            raise ValueError(f"missing metrics for benchmark task {task.task_id}")
        rows.append(
            {
                "task_id": task.task_id,
                "task_key": task_key,
                "tool_call_count": tool_calls.get(str(task.task_id), 0),
                **metrics,
            }
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output_dir / "task_metrics.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    count = len(rows)
    totals = {
        "tool_call_count": sum(row["tool_call_count"] for row in rows),
        "model_call_count": sum(row["model_call_count"] for row in rows),
        "input_tokens": sum(row["input_tokens"] for row in rows),
        "output_tokens": sum(row["output_tokens"] for row in rows),
        "total_tokens": sum(row["total_tokens"] for row in rows),
        "cache_read_tokens": sum(row["cache_read_tokens"] for row in rows),
        "model_latency_ms": sum(row["model_latency_ms"] for row in rows),
        "execution_time_seconds": sum(
            row["execution_time_seconds"] for row in rows
        ),
    }
    summary = {
        "num_tasks": count,
        "totals": totals,
        "per_task_averages": {
            key: value / count for key, value in totals.items()
        },
    }
    summary_path = output_dir / "metrics_summary.json"
    summary_path.write_text(
        json.dumps(summary, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def _load_tool_call_counts(output_dir: Path) -> dict[str, int]:
    detailed_paths = list(output_dir.glob("*_detailed.csv"))
    if len(detailed_paths) != 1:
        raise ValueError(
            "expected exactly one SOP-Bench detailed CSV in output directory"
        )
    with detailed_paths[0].open(encoding="utf-8", newline="") as stream:
        return {
            row["task_id"]: int(row.get("num_tool_calls", 0))
            for row in csv.DictReader(stream)
        }


def _load_checkpoint_metrics(output_dir: Path) -> dict[str, dict[str, Any]]:
    metrics: dict[str, dict[str, Any]] = {}
    paths = [
        *output_dir.glob("*_checkpoint.jsonl"),
        *output_dir.glob("*_task_results.jsonl"),
    ]
    for path in paths:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                task_metrics = record.get("model_metrics")
                if task_metrics is not None:
                    metrics[record["task_key"]] = task_metrics
    return metrics


def _task_key(task: dict[str, Any]) -> str:
    account_id = task.get("account_id")
    if isinstance(account_id, str) and account_id:
        return account_id
    return json.dumps(task, ensure_ascii=False, sort_keys=True, default=str)
