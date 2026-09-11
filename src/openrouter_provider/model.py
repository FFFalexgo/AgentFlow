"""Construct tracked OpenRouter chat models with local credentials."""

import os
import threading
from collections.abc import Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from time import perf_counter
from typing import Any, ClassVar

from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult
from langchain_core.callbacks import CallbackManagerForLLMRun
from dotenv import load_dotenv
from langchain_openrouter import ChatOpenRouter
from pydantic import PrivateAttr

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


class OpenRouterConfigurationError(ValueError):
    """Raised when OpenRouter credentials are unavailable."""


class BenchmarkChatOpenRouter(ChatOpenRouter):
    """ChatOpenRouter model with task-scoped SOP-Bench metrics."""

    defer_agent_structured_output: ClassVar[bool] = True

    _metrics_lock: threading.Lock = PrivateAttr(default_factory=threading.Lock)
    _task_context: ContextVar[str | None] = PrivateAttr(
        default_factory=lambda: ContextVar(
            "openrouter_benchmark_task",
            default=None,
        )
    )
    _task_metrics: dict[str, dict[str, int | float]] = PrivateAttr(
        default_factory=dict
    )

    @contextmanager
    def track_task(self, task_key: str):
        """Associate model usage and wall time with one benchmark task."""

        token = self._task_context.set(task_key)
        started_at = perf_counter()
        with self._metrics_lock:
            self._task_metrics.setdefault(task_key, _empty_task_metrics())
        try:
            yield
        finally:
            elapsed = perf_counter() - started_at
            with self._metrics_lock:
                self._task_metrics[task_key]["execution_time_seconds"] += elapsed
            self._task_context.reset(token)

    def benchmark_task_metrics(self) -> dict[str, dict[str, int | float]]:
        """Return an isolated snapshot of task-scoped benchmark metrics."""

        with self._metrics_lock:
            return {
                task_key: dict(metrics)
                for task_key, metrics in self._task_metrics.items()
            }

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        started_at = perf_counter()
        result = super()._generate(
            messages,
            stop=stop,
            run_manager=run_manager,
            **kwargs,
        )
        self._record_benchmark_usage(
            result,
            round((perf_counter() - started_at) * 1000),
        )
        return result

    def _record_benchmark_usage(
        self,
        result: ChatResult,
        latency_ms: int,
    ) -> None:
        task_key = self._task_context.get()
        if task_key is None:
            return
        messages = [
            generation.message
            for generation in result.generations
            if isinstance(generation.message, AIMessage)
        ]
        with self._metrics_lock:
            metrics = self._task_metrics.setdefault(
                task_key,
                _empty_task_metrics(),
            )
            for message in messages:
                usage = message.usage_metadata or {}
                details = usage.get("input_token_details") or {}
                input_tokens = int(usage.get("input_tokens", 0))
                output_tokens = int(usage.get("output_tokens", 0))
                metrics["model_call_count"] += 1
                metrics["input_tokens"] += input_tokens
                metrics["output_tokens"] += output_tokens
                metrics["total_tokens"] += int(
                    usage.get("total_tokens", input_tokens + output_tokens)
                )
                metrics["cache_read_tokens"] += _cache_read_tokens(details)
            metrics["model_latency_ms"] += latency_ms


def create_openrouter_model(
    model_name: str,
    reasoning_effort: str | None = None,
) -> BenchmarkChatOpenRouter:
    """Create a LangChain OpenRouter model using `OPENROUTER_API_KEY`."""

    load_dotenv(DEFAULT_ENV_FILE, override=False)
    api_key = os.getenv("OPENROUTER_API_KEY") or os.getenv(
        "OPEN_ROUTER_APIKEY"
    )
    if not api_key:
        raise OpenRouterConfigurationError(
            "OPENROUTER_API_KEY or OPEN_ROUTER_APIKEY is required in the "
            f"environment or {DEFAULT_ENV_FILE}."
        )
    if reasoning_effort is None:
        return BenchmarkChatOpenRouter(model=model_name, api_key=api_key)
    return BenchmarkChatOpenRouter(
        model=model_name,
        api_key=api_key,
        reasoning={"effort": reasoning_effort},
    )


def _cache_read_tokens(details: object) -> int:
    if not isinstance(details, Mapping):
        return 0
    value = details.get("cache_read", details.get("cache_read_tokens", 0))
    return int(value) if isinstance(value, int) else 0


def _empty_task_metrics() -> dict[str, int | float]:
    return {
        "model_call_count": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "cache_read_tokens": 0,
        "model_latency_ms": 0,
        "execution_time_seconds": 0.0,
    }
