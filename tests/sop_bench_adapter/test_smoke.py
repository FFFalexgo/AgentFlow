from types import SimpleNamespace

import pytest

from sop_bench_adapter.smoke import validate_benchmark_inputs


def test_input_smoke_reports_real_first_task_input() -> None:
    benchmark = SimpleNamespace(
        metadata=SimpleNamespace(input_columns=["account_id"]),
        tasks=[SimpleNamespace(task_id="0", inputs={"account_id": "ACC1"})],
    )

    assert validate_benchmark_inputs(benchmark) == {
        "input_columns": ["account_id"],
        "first_task_id": "0",
        "first_task_input": {"account_id": "ACC1"},
    }


def test_input_smoke_rejects_extra_fields() -> None:
    benchmark = SimpleNamespace(
        metadata=SimpleNamespace(input_columns=["account_id"]),
        tasks=[
            SimpleNamespace(
                task_id="0",
                inputs={"account_id": "ACC1", "revenue": 100},
            )
        ],
    )

    with pytest.raises(ValueError, match="do not match metadata"):
        validate_benchmark_inputs(benchmark)
