"""Aggregate token usage and model latency."""

import time
from threading import Lock
from typing import Any
from uuid import UUID

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from typing_extensions import override

Usage = dict[str, int]


class UsageCallback(BaseCallbackHandler):
    """Collect usage from every model call within one node attempt."""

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
    def on_llm_start(self, serialized: dict[str, Any], prompts: list[str], *, run_id: UUID, **_: Any) -> None:
        """Record the start time of one model call, keyed by its run ID."""

        with self._lock:
            self._call_started_at[run_id] = time.monotonic()

    @override
    def on_llm_end(self, response: LLMResult, *, run_id: UUID, **_: Any) -> None:
        """Add one completed model response to the attempt aggregate."""

        with self._lock:
            started_at = self._call_started_at.pop(run_id, None)
        if started_at is not None:
            elapsed_ms = int((time.monotonic() - started_at) * 1000)
            with self._lock:
                self._call_latency_ms += elapsed_ms

        try:
            generation = response.generations[0][0]
        except IndexError:
            return
        if not isinstance(generation, ChatGeneration):
            return
        message = generation.message
        if not isinstance(message, AIMessage) or not message.usage_metadata:
            return

        usage = message.usage_metadata
        details = usage.get("input_token_details") or {}
        cache_read_tokens = int(details.get("cache_read", 0))
        cache_write_5m_tokens = int(
            details.get("ephemeral_5m_input_tokens", 0)
        )
        cache_write_1h_tokens = int(
            details.get("ephemeral_1h_input_tokens", 0)
        )
        cache_write_5m_tokens += int(details.get("cache_creation", 0))
        input_tokens = int(usage.get("input_tokens", 0))
        output_tokens = int(usage.get("output_tokens", 0))
        with self._lock:
            self._calls += 1
            self._input_tokens += input_tokens
            self._output_tokens += output_tokens
            self._cache_read_tokens += cache_read_tokens
            self._cache_write_tokens += (
                cache_write_5m_tokens + cache_write_1h_tokens
            )
            self._model_latency_ms += _model_latency_ms(message)

    def snapshot(self) -> Usage | None:
        """Return an isolated aggregate, or null before the first response."""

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


def _model_latency_ms(message: AIMessage) -> int:
    metrics = message.response_metadata.get("metrics")
    if not isinstance(metrics, dict):
        return 0
    value = metrics.get("latencyMs", 0)
    if isinstance(value, list):
        return sum(int(item) for item in value)
    return int(value) if isinstance(value, int | float) else 0
