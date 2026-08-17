import csv
import json
from types import SimpleNamespace

from sop_bench_adapter.metrics import write_benchmark_metrics


class Model:
    def benchmark_task_metrics(self) -> dict:
        return {
            "ACC1": {
                "model_call_count": 2,
                "input_tokens": 100,
                "output_tokens": 20,
                "total_tokens": 120,
                "cache_read_tokens": 10,
                "model_latency_ms": 250,
                "execution_time_seconds": 1.5,
            },
            "ACC2": {
                "model_call_count": 3,
                "input_tokens": 200,
                "output_tokens": 30,
                "total_tokens": 230,
                "cache_read_tokens": 20,
                "model_latency_ms": 500,
                "execution_time_seconds": 2.5,
            },
        }


class EmptyModel:
    def benchmark_task_metrics(self) -> dict:
        return {}


def test_writes_per_task_and_summary_metrics(tmp_path) -> None:
    benchmark = SimpleNamespace(
        tasks=[
            SimpleNamespace(task_id="0", inputs={"account_id": "ACC1"}),
            SimpleNamespace(task_id="1", inputs={"account_id": "ACC2"}),
        ]
    )

    (tmp_path / "run_detailed.csv").write_text(
        "task_id,num_tool_calls\n0,6\n1,5\n",
        encoding="utf-8",
    )

    summary = write_benchmark_metrics(tmp_path, benchmark, Model())

    assert summary["totals"] == {
        "tool_call_count": 11,
        "model_call_count": 5,
        "input_tokens": 300,
        "output_tokens": 50,
        "total_tokens": 350,
        "cache_read_tokens": 30,
        "model_latency_ms": 750,
        "execution_time_seconds": 4.0,
    }
    assert summary["per_task_averages"]["tool_call_count"] == 5.5
    assert summary["per_task_averages"]["total_tokens"] == 175
    with (tmp_path / "task_metrics.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    assert [row["task_key"] for row in rows] == ["ACC1", "ACC2"]
    saved = json.loads((tmp_path / "metrics_summary.json").read_text())
    assert saved == summary


def test_uses_durable_checkpoint_metrics_after_process_restart(tmp_path) -> None:
    benchmark = SimpleNamespace(
        tasks=[SimpleNamespace(task_id="0", inputs={"account_id": "ACC1"})]
    )
    (tmp_path / "run_detailed.csv").write_text(
        "task_id,num_tool_calls\n0,6\n",
        encoding="utf-8",
    )
    checkpoint = {
        "task_id": "0",
        "task_key": "ACC1",
        "model_metrics": {
            "model_call_count": 2,
            "input_tokens": 100,
            "output_tokens": 20,
            "total_tokens": 120,
            "cache_read_tokens": 10,
            "model_latency_ms": 250,
            "execution_time_seconds": 1.5,
        },
    }
    (tmp_path / "run_task_results.jsonl").write_text(
        json.dumps(checkpoint) + "\n",
        encoding="utf-8",
    )

    summary = write_benchmark_metrics(tmp_path, benchmark, EmptyModel())

    assert summary["totals"]["total_tokens"] == 120
    assert summary["totals"]["tool_call_count"] == 6
