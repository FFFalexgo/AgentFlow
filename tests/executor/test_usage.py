from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from executor.usage import UsageCallback


def test_usage_callback_aggregates_model_calls() -> None:
    callback = UsageCallback()
    callback.on_llm_end(
        _response(
            input_tokens=1_000,
            output_tokens=100,
            cache_read=600,
            cache_creation=200,
            latency_ms=[120, 80],
        )
    )
    callback.on_llm_end(
        _response(
            input_tokens=500,
            output_tokens=50,
            cache_read=100,
            cache_write_1h=200,
            latency_ms=75,
        )
    )

    snapshot = callback.snapshot()
    assert snapshot is not None
    assert snapshot == {
        "input_tokens": 1_500,
        "output_tokens": 150,
        "cache_read_tokens": 700,
        "cache_write_tokens": 400,
        "model_latency_ms": 275,
    }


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
