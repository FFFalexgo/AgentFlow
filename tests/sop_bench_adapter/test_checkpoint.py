import json
import sys
from pathlib import Path


SOP_BENCH_SRC = (
    Path(__file__).resolve().parents[2] / "benchmarks" / "SOP-Bench" / "src"
)
sys.path.insert(0, str(SOP_BENCH_SRC))

from amazon_sop_bench.evaluation.evaluator import Evaluator
from amazon_sop_bench.types import Task, TaskResult


class Model:
    def benchmark_task_metrics(self) -> dict:
        return {"ACC1": {"total_tokens": 123, "execution_time_seconds": 1.5}}


class Agent:
    model_id = "model/test"

    def __init__(self) -> None:
        self.model = Model()


def test_checkpoint_is_written_and_can_be_reloaded(tmp_path) -> None:
    evaluator = Evaluator.__new__(Evaluator)
    evaluator.agent = Agent()
    evaluator.benchmark_name = "benchmark"
    evaluator.output_dir = tmp_path
    evaluator.checkpoint_path = tmp_path / "run_task_results.jsonl"
    evaluator.legacy_checkpoint_path = tmp_path / "run_checkpoint.jsonl"

    task = Task(task_id="0", inputs={"account_id": "ACC1"}, expected_output="A")
    result = TaskResult(
        task_id="0",
        success=True,
        predicted_output="A",
        expected_output="A",
        tool_calls=[{"tool": "lookup", "success": True}],
        execution_time=2.0,
    )

    evaluator._save_task_checkpoint(task, result)

    record = json.loads(evaluator.checkpoint_path.read_text(encoding="utf-8"))
    assert record["task_id"] == "0"
    assert record["inputs"] == {"account_id": "ACC1"}
    assert record["tool_calls"] == [{"tool": "lookup", "success": True}]
    assert record["model_metrics"]["total_tokens"] == 123
    assert evaluator._load_checkpoint_results() == {"0": result}


def test_checkpoint_loader_skips_an_incomplete_final_line(tmp_path) -> None:
    evaluator = Evaluator.__new__(Evaluator)
    evaluator.checkpoint_path = tmp_path / "run_task_results.jsonl"
    evaluator.legacy_checkpoint_path = tmp_path / "run_checkpoint.jsonl"
    evaluator.checkpoint_path.write_text(
        json.dumps(
            {
                "task_id": "0",
                "success": False,
                "predicted_output": "B",
                "expected_output": "A",
                "tool_calls": [],
                "execution_time": 3.0,
                "error": "mismatch",
            }
        )
        + "\n{",
        encoding="utf-8",
    )

    loaded = evaluator._load_checkpoint_results()

    assert list(loaded) == ["0"]
    assert loaded["0"].error == "mismatch"

    evaluator._repair_checkpoint()
    evaluator.agent = Agent()
    next_task = Task(
        task_id="1", inputs={"account_id": "ACC2"}, expected_output="B"
    )
    next_result = TaskResult(
        task_id="1",
        success=True,
        predicted_output="B",
        expected_output="B",
        tool_calls=[],
        execution_time=1.0,
    )
    evaluator._save_task_checkpoint(next_task, next_result)

    assert list(evaluator._load_checkpoint_results()) == ["0", "1"]


def test_task_results_extend_legacy_checkpoint_records(tmp_path) -> None:
    evaluator = Evaluator.__new__(Evaluator)
    evaluator.checkpoint_path = tmp_path / "run_task_results.jsonl"
    evaluator.legacy_checkpoint_path = tmp_path / "run_checkpoint.jsonl"
    legacy = {
        "task_id": "0",
        "success": True,
        "predicted_output": "A",
        "expected_output": "A",
        "tool_calls": [],
        "execution_time": 1.0,
        "error": None,
    }
    current = {
        "task_id": "1",
        "success": True,
        "predicted_output": "B",
        "expected_output": "B",
        "tool_calls": [],
        "execution_time": 1.0,
        "error": None,
    }
    evaluator.legacy_checkpoint_path.write_text(
        json.dumps(legacy) + "\n",
        encoding="utf-8",
    )
    evaluator.checkpoint_path.write_text(
        json.dumps(current) + "\n",
        encoding="utf-8",
    )

    assert list(evaluator._load_checkpoint_results()) == ["0", "1"]
