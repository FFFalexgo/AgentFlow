from uuid import uuid4

from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

import executor.telemetry.usage as usage_module
from executor.telemetry.usage import UsageCallback


def test_usage_callback_aggregates_model_calls() -> None:
    callback = UsageCallback()
    callback.on_llm_end(
        _response(
            input_tokens=1_000,
            output_tokens=100,
            cache_read=600,
            cache_creation=200,
            latency_ms=[120, 80],
        ),
        run_id=uuid4(),
    )
    callback.on_llm_end(
        _response(
            input_tokens=500,
            output_tokens=50,
            cache_read=100,
            cache_write_1h=200,
            latency_ms=75,
        ),
        run_id=uuid4(),
    )

    snapshot = callback.snapshot()
    assert snapshot is not None
    assert snapshot == {
        "input_tokens": 1_500,
        "output_tokens": 150,
        "cache_read_tokens": 700,
        "cache_write_tokens": 400,
        "model_latency_ms": 275,
        "call_latency_ms": 0,
    }


def test_usage_callback_tracks_call_latency(monkeypatch) -> None:
    run_id = uuid4()
    ticks = iter([100.0, 100.25])
    monkeypatch.setattr(usage_module.time, "monotonic", lambda: next(ticks))

    callback = UsageCallback()
    callback.on_llm_start({}, [], run_id=run_id)
    callback.on_llm_end(
        _response(input_tokens=10, output_tokens=5), run_id=run_id
    )

    snapshot = callback.snapshot()
    assert snapshot is not None
    assert snapshot["call_latency_ms"] == 250


def _response(
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read: int = 0,
    cache_creation: int = 0,
    cache_write_1h: int = 0,
    latency_ms: int | list[int] = 0,
) -> LLMResult:
    return LLMResult(
        generations=[
            [
                ChatGeneration(
                    message=AIMessage(
                        content="",
                        usage_metadata={
                            "input_tokens": input_tokens,
                            "output_tokens": output_tokens,
                            "total_tokens": input_tokens + output_tokens,
                            "input_token_details": {
                                "cache_read": cache_read,
                                "cache_creation": cache_creation,
                                "ephemeral_1h_input_tokens": cache_write_1h,
                            },
                        },
                        response_metadata={
                            "metrics": {"latencyMs": latency_ms}
                        },
                    )
                )
            ]
        ]
    )
