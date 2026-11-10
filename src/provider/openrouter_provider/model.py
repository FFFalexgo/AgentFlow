"""Construct OpenRouter chat models with normalized usage and bounded retries."""

import asyncio
import json
import logging
import math
import os
import re
import threading
from collections.abc import Generator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from copy import copy, deepcopy
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter
from typing import Any, ClassVar, Literal, TypedDict

import httpx
from dotenv import load_dotenv
from langchain_core.callbacks import (
    AsyncCallbackManagerForLLMRun,
    CallbackManagerForLLMRun,
)
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatResult
from langchain_openrouter import ChatOpenRouter
from langchain_openrouter.chat_models import _strip_internal_kwargs
from openrouter.chat import Chat
from pydantic import JsonValue, PrivateAttr

from provider.errors import ProviderInvocationError
from provider.usage import ModelUsage, model_usage, normalize_token_count, openai_usage_metadata

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
REQUEST_TIMEOUT_SECONDS = 240
PROVIDER_MAX_RETRIES = 2
logger = logging.getLogger(__name__)


class OpenRouterRequestError(ProviderInvocationError):
    """An OpenRouter request failed permanently or exhausted its retry budget."""

    retryable: ClassVar[bool] = False


class FailureDetails(TypedDict, total=False):
    """Allowlisted diagnostics from an unsuccessful OpenRouter request."""

    kind: str
    message: str
    status_code: int
    code: str
    request_id: str
    generation_id: str
    provider: str
    finish_reason: str
    native_finish_reason: str
    error_type: str
    provider_code: str
    usage: ModelUsage


class _RequestFailure(Exception):
    """An inspected provider response, before applying the retry policy."""

    def __init__(self, details: FailureDetails, retryable: bool) -> None:
        """Retain inspected failure details and the adapter's retry decision."""

        super().__init__(details["message"])
        self.details = details
        self.retryable = retryable


class OpenRouterConfigurationError(ValueError):
    """Raised when OpenRouter credentials are unavailable."""


class BenchmarkChatOpenRouter(ChatOpenRouter):
    """ChatOpenRouter model with safe completions and scoped request retries."""

    defer_agent_structured_output: ClassVar[bool] = True
    # Buffer responses so failed completions never reach tool execution.
    disable_streaming: Literal[True] = True
    max_retries: int = 0

    _retry_lock: threading.Lock = PrivateAttr(default_factory=threading.Lock)
    _node_retries: dict[str, int] = PrivateAttr(default_factory=dict)
    _node_context: ContextVar[str | None] = PrivateAttr(
        default_factory=lambda: ContextVar("openrouter_node", default=None)
    )

    @contextmanager
    def node_scope(self, node_key: str) -> Generator[None]:
        """Share one retry budget across a node's calls and ordinary attempts."""
        token = self._node_context.set(node_key)
        try:
            yield
        finally:
            self._node_context.reset(token)

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Run async generation synchronously while preserving context variables.

        Use a worker thread when the caller already has a running event loop.
        """
        coroutine = self._agenerate(messages, stop, run_manager, **kwargs)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coroutine)
        # AgentFlow's async entry point invokes a synchronous node agent.
        # Use a cancellable async request in its own loop, preserving context.
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(copy_context().run, asyncio.run, coroutine).result()

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: (
            AsyncCallbackManagerForLLMRun | CallbackManagerForLLMRun | None
        ) = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Generate a buffered completion with deadlines and bounded retries.

        Share the retry budget within an active node scope; otherwise keep it
        local to this call. Task usage aggregation belongs to the caller.

        Raises:
            OpenRouterRequestError: A permanent failure occurs or the provider
                retry budget is exhausted.
        """
        routing = kwargs.get("provider", self._default_params.get("provider")) or {}
        providers = routing.get("only")
        if not providers and routing.get("allow_fallbacks") is False:
            providers = routing.get("order")
        message_dicts, params = self._create_message_dicts(messages, stop)
        params = {**params, **kwargs, "stream": False, "retries": None}
        _strip_internal_kwargs(params)
        node_key = self._node_context.get()
        if (
            node_key is not None
            and self.model_name == "google/gemma-4-26b-a4b-it"
            and providers
            and all(name.lower() == "cloudflare" for name in providers)
            and params.get("tool_choice") == "required"
        ):
            # Forced tool selection repeated completed lookups on this route.
            # Keep ToolStrategy's submission schema and result validation.
            params["tool_choice"] = "auto"
        local_retries = 0
        failures: list[str] = []
        retry_pending = False
        last_error: Exception | None = None
        last_details: FailureDetails = {}
        while True:
            if retry_pending:
                with self._retry_lock:
                    used = self._node_retries.get(node_key, 0) if node_key else local_retries
                    if used >= PROVIDER_MAX_RETRIES:
                        raise OpenRouterRequestError(
                            f"OpenRouter request failed. Retries used: {used}/{PROVIDER_MAX_RETRIES}.\n"
                            + "\n".join(failures),
                            provider="openrouter", model_id=self.model_name,
                            diagnostics={
                                key: last_details[key]
                                for key in ("status_code", "request_id")
                                if key in last_details
                            },
                            usage=last_details.get("usage"),
                            response_id=last_details.get("generation_id"),
                        ) from last_error
                    # Spend the retry when it starts, not when backoff is scheduled.
                    if node_key:
                        self._node_retries[node_key] = used + 1
                    else:
                        local_retries = used + 1
            request_started = perf_counter()
            try:
                async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                    response = await self._send_request(message_dicts, params)
                result = self._create_chat_result(response)
                for generation in result.generations:
                    message = generation.message
                    usage = model_usage(
                        message.usage_metadata, cost=message.response_metadata.get("cost"),
                    )
                    if usage is not None:
                        message.response_metadata["model_usage"] = usage
                break
            except (_RequestFailure, TimeoutError, httpx.TransportError) as error:
                last_error = error
                if isinstance(error, _RequestFailure):
                    details, retryable = error.details, error.retryable
                else:
                    timed_out = isinstance(error, (TimeoutError, httpx.TimeoutException))
                    details = {
                        "kind": "timeout" if timed_out else "transport_error",
                        "message": f"OpenRouter request failed: {type(error).__name__}.",
                    }
                    retryable = True
                last_details = details
                rate_limited = (
                    details.get("status_code") == 429 or details.get("code") == "429"
                )
                retry_delay_seconds = 60 if rate_limited else 1
                with self._retry_lock:
                    used = self._node_retries.get(node_key, 0) if node_key else local_retries
                    will_retry = retryable and used < PROVIDER_MAX_RETRIES
                    event = {
                        **details,
                        "at": datetime.now(timezone.utc).isoformat(),
                        "model": self.model_name,
                        "elapsed_seconds": round(perf_counter() - request_started, 3),
                        "timeout_seconds": REQUEST_TIMEOUT_SECONDS,
                        "provider_retries_used": used,
                        "provider_max_retries": PROVIDER_MAX_RETRIES,
                        "will_retry": will_retry,
                        "retry_delay_seconds": retry_delay_seconds if will_retry else 0,
                    }
                    failures.append(json.dumps(event))
                logger.warning("OpenRouter request failure: %s", json.dumps(event))
                if not will_retry:
                    raise OpenRouterRequestError(
                        f"OpenRouter request failed. Retries used: {used}/{PROVIDER_MAX_RETRIES}.\n"
                        + "\n".join(failures),
                        provider="openrouter", model_id=self.model_name,
                        diagnostics={
                            key: details[key]
                            for key in ("status_code", "request_id")
                            if key in details
                        },
                        usage=details.get("usage"),
                        response_id=details.get("generation_id"),
                    ) from error
                await asyncio.sleep(retry_delay_seconds)
                retry_pending = True
        return result

    async def _send_request(
        self, messages: list[dict[str, Any]], params: dict[str, Any],
    ) -> dict[str, Any]:
        """Read and inspect raw JSON before the SDK drops unknown error fields."""
        payload: dict[str, Any] = {}

        async def inspect_response(response: httpx.Response) -> None:
            """Read nonredirect response JSON and reject failed completions."""

            nonlocal payload
            if response.has_redirect_location:
                return
            await response.aread()
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            self._check_response(payload, response.status_code, response.headers)

        config = self.client.sdk_configuration
        # Each call can run in a different event loop; never share pooled async
        # connections across loops. The request owns and closes this transport.
        async with httpx.AsyncClient(
            headers=getattr(config.async_client, "headers", None),
            follow_redirects=True,
            event_hooks={"response": [inspect_response]},
        ) as transport:
            request_config = copy(config)
            request_config.async_client = transport
            request_config.async_client_supplied = True
            request_config.retry_config = None
            chat = Chat(request_config, parent_ref=self.client)
            request_params = {
                **params,
                "retries": None,
                "timeout_ms": REQUEST_TIMEOUT_SECONDS * 1000,
            }
            await chat.send_async(
                messages=messages, **request_params,
            )
        return payload

    def _check_response(
        self, payload: Any, status: int, headers: httpx.Headers,
    ) -> None:
        """Reject error completions, retaining only bounded diagnostic fields."""
        if not isinstance(payload, dict):
            payload = {}
        choices = payload.get("choices")
        if not isinstance(choices, list):
            choices = []
        failed_choice = next((
            choice for choice in choices if isinstance(choice, dict)
            and (choice.get("error") or choice.get("finish_reason") == "error")
        ), {})
        error = payload.get("error") or failed_choice.get("error") or {}
        if status < 400 and not error and not failed_choice and choices:
            return
        if not isinstance(error, dict):
            error = {"message": error}
        metadata = error.get("metadata") or {}
        if not isinstance(metadata, dict):
            metadata = {}
        secret = self.openrouter_api_key.get_secret_value()
        details: FailureDetails = {
            "kind": (
                "response_error" if error or failed_choice or status >= 400
                else "invalid_response"
            ),
            "status_code": status,
            "message": _safe_text(error.get("message"), secret) or (
                "Provider returned an error or no completion; "
                "no further detail supplied."
            ),
        }
        for key, value in {
            "code": error.get("code"),
            "request_id": headers.get("x-request-id") or headers.get("request-id"),
            "generation_id": payload.get("id"),
            "provider": payload.get("provider") or metadata.get("provider_name"),
            "finish_reason": failed_choice.get("finish_reason"),
            "native_finish_reason": failed_choice.get("native_finish_reason"),
            "error_type": metadata.get("error_type"),
            "provider_code": metadata.get("provider_code"),
        }.items():
            if text := _safe_text(value, secret):
                details[key] = text
        usage = payload.get("usage")
        if isinstance(usage, dict):
            try:
                if all(key in usage for key in ("prompt_tokens", "completion_tokens", "total_tokens")):
                    details["usage"] = model_usage(openai_usage_metadata(usage)) or {}
                else:
                    partial: ModelUsage = {}
                    if "prompt_tokens" in usage:
                        partial["input_tokens"] = normalize_token_count(usage["prompt_tokens"])
                    if "completion_tokens" in usage:
                        partial["output_tokens"] = normalize_token_count(usage["completion_tokens"])
                    if "total_tokens" in usage:
                        partial["total_tokens"] = normalize_token_count(usage["total_tokens"])
                    details["usage"] = partial
            except ValueError:
                logger.warning("OpenRouter error response included invalid usage metadata.")
            cost = usage.get("cost")
            if isinstance(cost, (int, float)) and not isinstance(cost, bool) and math.isfinite(cost) and cost >= 0:
                details.setdefault("usage", {})["cost"] = cost
        code = details.get("code", "")
        error_status = int(code) if code.isdecimal() else status
        permanent = any(
            400 <= value < 500 and value not in {408, 425, 429}
            for value in (status, error_status)
        )
        raise _RequestFailure(details, retryable=not permanent)


def create_openrouter_model(
    model_name: str,
    reasoning_effort: str | None = None,
    *,
    provider: Mapping[str, JsonValue] | None = None,
    api_key: str | None = None,
) -> BenchmarkChatOpenRouter:
    """Create an OpenRouter model with model defaults or explicit routing.

    Args:
        model_name: OpenRouter model identifier.
        reasoning_effort: Optional reasoning effort for the model.
        provider: OpenRouter provider preferences, such as only, order, and
            allow_fallbacks. Omit to use Google Vertex for Gemma 4 26B A4B
            and OpenRouter's default routing for other models. An explicit
            mapping, including an empty mapping, overrides the model default.
        api_key: Explicit credential. When omitted, load local environment
            defaults and read the supported API-key environment variables.
    """

    if api_key is None:
        load_dotenv(DEFAULT_ENV_FILE, override=False)
        api_key = os.getenv("OPENROUTER_API_KEY") or os.getenv(
            "OPEN_ROUTER_APIKEY"
        )
    if not api_key:
        raise OpenRouterConfigurationError(
            "OPENROUTER_API_KEY or OPEN_ROUTER_APIKEY is required in the "
            f"environment or {DEFAULT_ENV_FILE}."
        )
    return BenchmarkChatOpenRouter(
        model=model_name,
        api_key=api_key,
        reasoning={"effort": reasoning_effort} if reasoning_effort is not None else None,
        openrouter_provider=resolve_provider_routing(model_name, provider),
    )


def resolve_provider_routing(
    model_name: str,
    provider: Mapping[str, JsonValue] | None = None,
) -> dict[str, JsonValue] | None:
    """Resolve independent routing preferences for clients and provenance."""
    if provider is not None:
        return deepcopy(dict(provider))
    if model_name == "google/gemma-4-26b-a4b-it":
        return {"only": ["google-vertex/global"], "allow_fallbacks": False}
    return None


def _safe_text(value: object, secret: str) -> str:
    """Bound scalar error fields and redact credentials before persistence."""
    if not isinstance(value, (str, int, float)):
        return ""
    text = str(value).replace(secret, "[redacted]") if secret else str(value)
    text = re.sub(r"(?i)bearer\s+\S+|sk-[\w-]+", "[redacted]", text)
    text = re.sub(
        r"(?i)(api[_-]?key|authorization|token)\s*[:=]\s*[^\s,;]+",
        r"\1=[redacted]", text,
    )
    return text[:1000]
