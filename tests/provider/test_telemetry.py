"""Provider-owned model attribution and invocation usage aggregation."""

import asyncio
from uuid import uuid4

import pytest
from langchain_core.callbacks import BaseCallbackHandler, CallbackManager
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from pydantic import ValidationError

import provider.telemetry as telemetry_module
from provider import ModelHandle, ModelMetadata, ProviderInvocationError
from provider.telemetry import ModelUsageRecorder


def recorder():
    return ModelUsageRecorder()


@pytest.mark.parametrize("callback_container", ["none", "list", "manager"])
def test_handle_automatically_records_all_invocation_modes_and_preserves_callbacks(callback_container):
    class Observer(BaseCallbackHandler):
        calls = 0

        def on_llm_end(self, response, **kwargs):
            self.calls += 1

    observer = Observer()
    request_observer = Observer()
    callbacks = (
        CallbackManager([observer]) if callback_container == "manager"
        else [observer] if callback_container == "list" else None
    )
    model = FakeMessagesListChatModel(
        callbacks=callbacks,
        responses=[AIMessage("done", response_metadata={
            "model_usage": {"input_tokens": 2, "output_tokens": 3},
        })],
    )
    handle = ModelHandle(model, ModelMetadata(profile="executor", model_id="model-one", provider="bedrock", parameters={}, region=None))
    assert handle.usage is None
    handlers = model.callbacks.handlers if isinstance(model.callbacks, CallbackManager) else model.callbacks
    assert handlers.count(handle.telemetry) == 1
    config = {"callbacks": [request_observer]}
    model.invoke("Sync.", config=config)
    list(model.stream("Stream.", config=config))

    async def invoke():
        await model.ainvoke("Async.", config=config)
        return [chunk async for chunk in model.astream("Async stream.", config=config)]

    asyncio.run(invoke())
    assert handle.usage["input_tokens"] == 8
    assert handle.usage["output_tokens"] == 12
    assert handle.telemetry.snapshot() == handle.usage
    assert observer.calls == (0 if callbacks is None else 4)
    assert request_observer.calls == 4
    if isinstance(callbacks, CallbackManager):
        assert callbacks.handlers == [observer]
    elif callbacks is not None:
        assert callbacks == [observer]
    handle.usage["input_tokens"] = 100
    assert handle.usage["input_tokens"] == 8
    assert handle.usage["input_tokens"] == 8


@pytest.mark.parametrize("failed", [False, True])
def test_recorder_counts_each_completed_call_once(failed):
    callback = recorder()
    message = AIMessage(
        "done", id="provider-response",
        response_metadata={"model_usage": {"input_tokens": 2, "output_tokens": 3, "total_tokens": 5}},
    )
    response = LLMResult(generations=[[ChatGeneration(message=message)]])
    error = ProviderInvocationError("Failed.", usage={"input_tokens": 2, "output_tokens": 3})
    for _ in range(2):
        run_id = uuid4()
        callback.on_chat_model_start({}, [[]], run_id=run_id)
        for _ in range(2):
            if failed:
                callback.on_llm_error(error, run_id=run_id)
            else:
                callback.on_llm_end(response, run_id=run_id)

    assert callback.snapshot()["input_tokens"] == 4
    assert callback.snapshot()["output_tokens"] == 6


def test_recorder_aggregates_model_calls_and_caller_duration(monkeypatch) -> None:
    ticks = iter([100.0, 100.25, 101.0, 101.5])
    monkeypatch.setattr(telemetry_module.time, "monotonic", lambda: next(ticks))
    callback = recorder()
    run_id = uuid4()
    callback.on_llm_start({}, [], run_id=run_id)
    callback.on_llm_end(
        _response(
            input_tokens=1_000,
            output_tokens=100,
            cache_read=600,
            cache_write=200,
            latency_ms=200,
        ),
        run_id=run_id,
    )
    run_id = uuid4()
    callback.on_llm_start({}, [], run_id=run_id)
    callback.on_llm_end(
        _response(
            input_tokens=500,
            output_tokens=50,
            cache_read=100,
            cache_write=200,
            latency_ms=75,
        ),
        run_id=run_id,
    )

    snapshot = callback.snapshot()
    assert snapshot is not None
    assert snapshot == {
        "input_tokens": 1_500,
        "output_tokens": 150,
        "cache_read_tokens": 700,
        "cache_write_tokens": 400,
        "model_latency_ms": 275,
        "call_latency_ms": 750,
    }


def test_failed_response_retains_provider_usage_and_measures_caller_duration(monkeypatch):
    ticks = iter([100.0, 100.25])
    monkeypatch.setattr(telemetry_module.time, "monotonic", lambda: next(ticks))
    run_id = uuid4()
    callback = recorder()
    callback.on_llm_start({}, [], run_id=run_id)
    callback.on_llm_error(ProviderInvocationError("Failed.", usage={
        "input_tokens": 10, "output_tokens": 5, "model_latency_ms": 75,
        "cost": 0.1,
    }), run_id=run_id)

    assert callback.snapshot() == {
        "input_tokens": 10, "output_tokens": 5, "cache_read_tokens": 0,
        "cache_write_tokens": 0, "model_latency_ms": 75, "call_latency_ms": 250,
    }


@pytest.mark.parametrize("failed", [False, True])
def test_finished_call_without_usage_retains_caller_duration(monkeypatch, failed):
    ticks = iter([100.0, 100.25])
    monkeypatch.setattr(telemetry_module.time, "monotonic", lambda: next(ticks))
    callback = recorder()
    assert callback.snapshot() is None
    run_id = uuid4()
    callback.on_chat_model_start({}, [[]], run_id=run_id)
    if failed:
        callback.on_llm_error(ProviderInvocationError("Failed."), run_id=run_id)
    else:
        callback.on_llm_end(
            LLMResult(generations=[[ChatGeneration(message=AIMessage("done"))]]),
            run_id=run_id,
        )

    assert callback.snapshot() == {
        "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0,
        "cache_write_tokens": 0, "model_latency_ms": 0, "call_latency_ms": 250,
    }


def _metadata(**overrides):
    fields = {
        "profile": "executor", "model_id": "configured-model", "provider": "codex",
        "parameters": {"reasoning_effort": "high", "nested": {"items": [1, 2]}}, "region": None,
    }
    return ModelMetadata(**(fields | overrides))


def test_metadata_serializes_to_json_and_can_omit_unset_fields():
    metadata = _metadata(profile=None)
    assert metadata.model_dump(mode="json") == {
        "profile": None, "model_id": "configured-model", "provider": "codex",
        "parameters": {"reasoning_effort": "high", "nested": {"items": [1, 2]}}, "region": None,
    }
    assert metadata.model_dump(mode="json", exclude_none=True) == {
        "model_id": "configured-model", "provider": "codex",
        "parameters": {"reasoning_effort": "high", "nested": {"items": [1, 2]}},
    }


def test_metadata_is_deeply_immutable():
    metadata = _metadata()
    with pytest.raises(ValidationError):
        metadata.model_id = "other"
    with pytest.raises(TypeError):
        metadata.parameters["reasoning_effort"] = "low"
    with pytest.raises(TypeError):
        metadata.parameters["nested"]["items"] = ()
    dumped = metadata.model_dump(mode="json")
    dumped["parameters"]["nested"]["items"].append(3)
    assert metadata.parameters["nested"]["items"] == (1, 2)


@pytest.mark.parametrize(
    "overrides",
    [
        {"model_id": " "}, {"profile": ""}, {"region": "  "}, {"provider": "unknown"},
        {"parameters": {"api_key": "x"}}, {"parameters": {"nested": {"token": "x"}}},
        {"parameters": {"value": float("nan")}}, {"unexpected": 1},
    ],
)
def test_metadata_rejects_invalid_or_unsafe_values(overrides):
    with pytest.raises(ValueError):
        _metadata(**overrides)


def _response(
    *,
    input_tokens: int,
    output_tokens: int,
    cache_read: int = 0,
    cache_write: int = 0,
    latency_ms: int = 0,
) -> LLMResult:
    return LLMResult(
        generations=[
            [
                ChatGeneration(
                    message=AIMessage(
                        content="",
                        response_metadata={"model_usage": {
                            "input_tokens": input_tokens,
                            "output_tokens": output_tokens,
                            "total_tokens": input_tokens + output_tokens,
                            "cache_read_tokens": cache_read,
                            "cache_write_tokens": cache_write,
                            "model_latency_ms": latency_ms,
                        }},
                    )
                )
            ]
        ]
    )
