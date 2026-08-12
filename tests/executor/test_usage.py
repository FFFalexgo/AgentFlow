from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from executor.usage import ModelCall, UsageCallback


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
        "model_call_count": 2,
        "tool_call_counts": {},
        "input_tokens": 1_500,
        "output_tokens": 150,
        "cache_read_tokens": 700,
        "cache_write_tokens": 400,
        "model_latency_ms": 275,
    }
    assert callback.model_calls() == []


def test_usage_callback_optionally_records_minimal_model_calls() -> None:
    callback = UsageCallback(record_model_calls=True)
    callback.on_llm_end(
        _response(
            input_tokens=250,
            output_tokens=30,
            cache_read=100,
            latency_ms=420,
        )
    )

    calls = callback.model_calls()
    assert len(calls) == 1
    assert calls[0] == ModelCall(
        call_index=1,
        input_tokens=250,
        output_tokens=30,
        cache_read_tokens=100,
        cache_write_tokens=0,
        model_latency_ms=420,
    )
def test_detailed_call_indexes_are_sequential() -> None:
    callback = UsageCallback(record_model_calls=True)
    callback.on_llm_end(_response(input_tokens=1, output_tokens=1))
    callback.on_llm_end(_response(input_tokens=2, output_tokens=2))

    assert [call.call_index for call in callback.model_calls()] == [1, 2]
    assert callback.snapshot()["model_call_count"] == 2


def test_usage_callback_counts_each_tool_name() -> None:
    callback = UsageCallback()
    callback.on_tool_start({"name": "read_file"}, "secret input")
    callback.on_tool_start({"name": "read_file"}, "other input")
    callback.on_tool_start({"name": "grep"}, "pattern")
    callback.on_llm_end(_response(input_tokens=1, output_tokens=1))

    assert callback.snapshot()["tool_call_counts"] == {
        "read_file": 2,
        "grep": 1,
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
    response_metadata = {"metrics": {"latencyMs": latency_ms}}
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
                        response_metadata=response_metadata,
                    )
                )
            ]
        ]
    )
