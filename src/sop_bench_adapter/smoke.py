"""Preflight checks for SOP-Bench task inputs."""

from typing import Any


def validate_benchmark_inputs(benchmark: Any) -> dict[str, Any]:
    """Verify loaded task inputs match the benchmark metadata exactly."""

    expected = list(benchmark.metadata.input_columns)
    if not expected:
        raise ValueError("benchmark metadata defines no input columns")
    if not benchmark.tasks:
        raise ValueError("benchmark contains no tasks")

    expected_keys = set(expected)
    for task in benchmark.tasks:
        actual_keys = set(task.inputs)
        if actual_keys != expected_keys:
            raise ValueError(
                f"task {task.task_id} inputs {sorted(actual_keys)} do not "
                f"match metadata input columns {sorted(expected_keys)}"
            )

    return {
        "input_columns": expected,
        "first_task_id": benchmark.tasks[0].task_id,
        "first_task_input": benchmark.tasks[0].inputs,
    }
