"""In-memory aggregation of model usage across the calls of one handle."""

import time
from threading import Lock
from typing import Annotated, Any, TypedDict
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from pydantic import ConfigDict, Field, with_config
from typing_extensions import override

from provider.errors import ProviderError
from provider.usage import ModelUsage


@with_config(ConfigDict(extra="forbid", strict=True))
class UsageTotals(TypedDict):
    """Usage summed over every model call one recorder observed."""

    input_tokens: Annotated[int, Field(ge=0)]
    output_tokens: Annotated[int, Field(ge=0)]
    cache_read_tokens: Annotated[int, Field(ge=0)]
    cache_write_tokens: Annotated[int, Field(ge=0)]
    model_latency_ms: Annotated[int, Field(ge=0)]
    call_latency_ms: Annotated[int, Field(ge=0)]


class ModelUsageRecorder(BaseCallbackHandler):
    """Aggregate usage across the model calls of one handle, in memory."""

    run_inline = True
    raise_error = False

    def __init__(self) -> None:
        super().__init__()
        self._lock = Lock()
        self._calls = 0
        self._input_tokens = 0
        self._output_tokens = 0
        self._cache_read_tokens = 0
        self._cache_write_tokens = 0
        self._model_latency_ms = 0
        self._call_latency_ms = 0
        self._call_started_at: dict[UUID, float] = {}

    @override
    def on_llm_start(
        self, serialized: dict[str, Any], prompts: list[str], *,
        run_id: UUID, **_: Any,
    ) -> None:
        """Record the start time of one model call, keyed by its run ID."""

        with self._lock:
            self._call_started_at[run_id] = time.monotonic()

    @override
    def on_chat_model_start(
        self, serialized: dict[str, Any], messages: list[list[Any]], *,
        run_id: UUID, **kwargs: Any,
    ) -> None:
        self.on_llm_start(serialized, [], run_id=run_id)

    @override
    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **_: Any) -> None:
        """Aggregate one completed response."""

        usage: ModelUsage | None = None
        if response.generations and response.generations[0]:
            generation = response.generations[0][0]
            if isinstance(generation, ChatGeneration) and isinstance(generation.message, AIMessage):
                usage = generation.message.response_metadata.get("model_usage")
        self._finish(run_id, usage)

    @override
    def on_llm_error(self, error: BaseException, *, run_id: UUID, **_: Any) -> None:
        """Retain available normalized provider usage from a failed request."""

        self._finish(run_id, error.usage if isinstance(error, ProviderError) else None)

    def _finish(self, run_id: UUID, usage: ModelUsage | None) -> None:
        with self._lock:
            started_at = self._call_started_at.pop(run_id, None)
            if started_at is None:
                return
            self._calls += 1
            self._call_latency_ms += int((time.monotonic() - started_at) * 1000)
            if usage is not None:
                self._input_tokens += usage.get("input_tokens", 0)
                self._output_tokens += usage.get("output_tokens", 0)
                self._cache_read_tokens += usage.get("cache_read_tokens", 0)
                self._cache_write_tokens += usage.get("cache_write_tokens", 0)
                self._model_latency_ms += usage.get("model_latency_ms", 0)

    def snapshot(self) -> UsageTotals | None:
        """Return an isolated aggregate, or null before the first completed call."""

        with self._lock:
            if self._calls == 0:
                return None
            return {
                "input_tokens": self._input_tokens,
                "output_tokens": self._output_tokens,
                "cache_read_tokens": self._cache_read_tokens,
                "cache_write_tokens": self._cache_write_tokens,
                "model_latency_ms": self._model_latency_ms,
                "call_latency_ms": self._call_latency_ms,
            }
