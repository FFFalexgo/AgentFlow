"""Collect aggregate model and tool usage."""

from dataclasses import dataclass
from threading import Lock
from typing import Any

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, LLMResult
from typing_extensions import override

Usage = dict[str, Any]


@dataclass(frozen=True, slots=True)
class ModelCall:
    """Usage recorded for one completed model call."""

    call_index: int
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int
    model_latency_ms: int


class UsageCallback(BaseCallbackHandler):
    """Collect model usage and per-tool call counts for one attempt."""

    def __init__(self, record_model_calls: bool = False) -> None:
        super().__init__()
        self._lock = Lock()
        self._record_model_calls = record_model_calls
        self._calls = 0
        self._input_tokens = 0
        self._output_tokens = 0
        self._cache_read_tokens = 0
        self._cache_write_tokens = 0
        self._model_latency_ms = 0
        self._tool_call_counts: dict[str, int] = {}
        self._model_calls: list[ModelCall] = []

    @override
    def on_llm_end(
        self,
        response: LLMResult,
        **_: Any,
    ) -> None:
        """Add one completed model response to the attempt trace."""

        try:
            generation = response.generations[0][0]
        except IndexError:
            return
        if not isinstance(generation, ChatGeneration):
            return
        message = generation.message
        if not isinstance(message, AIMessage):
            return

        usage = message.usage_metadata or {}
        details = usage.get("input_token_details") or {}
        cache_read_tokens = int(details.get("cache_read", 0))
        cache_write_tokens = (int(details.get("ephemeral_5m_input_tokens", 0)) + 
                              int(details.get("ephemeral_1h_input_tokens", 0)) + 
                              int(details.get("cache_creation", 0)))
        input_tokens = int(usage.get("input_tokens", 0))
        output_tokens = int(usage.get("output_tokens", 0))
        latency_ms = _model_latency_ms(message)
        with self._lock:
            self._calls += 1
            if self._record_model_calls:
                self._model_calls.append(
                    ModelCall(
                        call_index=self._calls,
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        cache_read_tokens=cache_read_tokens,
                        cache_write_tokens=cache_write_tokens,
                        model_latency_ms=latency_ms,
                    )
                )
            self._input_tokens += input_tokens
            self._output_tokens += output_tokens
            self._cache_read_tokens += cache_read_tokens
            self._cache_write_tokens += cache_write_tokens
            self._model_latency_ms += latency_ms

    @override
    def on_tool_start(
        self,
        serialized: dict[str, Any],
        input_str: str,
        **_: Any,
    ) -> None:
        """Count one tool execution without retaining its payload."""

        del input_str
        name = str(serialized.get("name") or "unknown_tool")
        with self._lock:
            self._tool_call_counts[name] = (
                self._tool_call_counts.get(name, 0) + 1
            )

    def snapshot(self) -> Usage | None:
        """Return isolated aggregate usage, or null before a model response."""

        with self._lock:
            if self._calls == 0:
                return None
            return {
                "model_call_count": self._calls,
                "tool_call_counts": dict(self._tool_call_counts),
                "input_tokens": self._input_tokens,
                "output_tokens": self._output_tokens,
                "cache_read_tokens": self._cache_read_tokens,
                "cache_write_tokens": self._cache_write_tokens,
                "model_latency_ms": self._model_latency_ms,
            }

    def model_calls(self) -> list[ModelCall]:
        """Return optional minimal records for successful model calls."""

        with self._lock:
            return list(self._model_calls)


def _model_latency_ms(message: AIMessage) -> int:
    metrics = message.response_metadata.get("metrics")
    if not isinstance(metrics, dict):
        return 0
    value = metrics.get("latencyMs", 0)
    if isinstance(value, list):
        return sum(int(item) for item in value)
    return int(value) if isinstance(value, int | float) else 0
