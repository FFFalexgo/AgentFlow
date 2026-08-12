from benchmarks.codex_document_access import (
    VARIANTS,
    _build_schedule,
    _summarize_results,
)


def test_schedule_contains_every_variant_and_repetition_once() -> None:
    schedule = _build_schedule(
        variants=VARIANTS,
        repetitions=3,
        seed=7,
    )

    assert len(schedule) == 12
    assert sorted(schedule) == sorted(
        (repetition, variant)
        for repetition in range(1, 4)
        for variant in VARIANTS
    )
    assert schedule == _build_schedule(
        variants=VARIANTS,
        repetitions=3,
        seed=7,
    )


def test_summary_uses_completed_run_medians() -> None:
    results = [
        {
            "variant": "current",
            "status": "completed",
            "wall_latency_ms": 300,
            "usage": {"input_tokens": 42_000},
            "model_calls": [{}, {}, {}],
        },
        {
            "variant": "current",
            "status": "completed",
            "wall_latency_ms": 100,
            "usage": {"input_tokens": 40_000},
            "model_calls": [{}, {}, {}],
        },
        {
            "variant": "current",
            "status": "failed",
            "wall_latency_ms": None,
            "usage": None,
            "model_calls": [],
        },
    ]

    summary = _summarize_results(results)

    assert summary["current"] == {
        "runs": 3,
        "completed_runs": 2,
        "failed_runs": 1,
        "median_input_tokens": 41_000,
        "median_wall_latency_ms": 200,
        "median_model_calls": 3.0,
    }
    assert summary["known_document"]["runs"] == 0
    assert summary["known_document"]["median_input_tokens"] is None
