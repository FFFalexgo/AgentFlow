"""Provider-owned normalization of per-response usage and reported latency."""

import math
from collections.abc import Mapping
from typing import Annotated, TypedDict

from langchain_core.messages.ai import InputTokenDetails, UsageMetadata
from pydantic import ConfigDict, Field, TypeAdapter, with_config


@with_config(ConfigDict(extra="forbid", strict=True))
class ModelUsage(TypedDict, total=False):
    """Validated per-call metrics; unavailable values are omitted."""

    input_tokens: Annotated[int, Field(ge=0)]
    output_tokens: Annotated[int, Field(ge=0)]
    total_tokens: Annotated[int, Field(ge=0)]
    cache_read_tokens: Annotated[int, Field(ge=0)]
    cache_write_tokens: Annotated[int, Field(ge=0)]
    model_latency_ms: Annotated[int, Field(ge=0)]
    cost: Annotated[float, Field(ge=0, allow_inf_nan=False)]


MODEL_USAGE_ADAPTER = TypeAdapter(ModelUsage)


def model_usage(
    usage: UsageMetadata | None, *, model_latency_ms: int | None = None,
    cost: float | None = None,
) -> ModelUsage | None:
    """Build the provider's canonical record without changing LangChain usage.

    LangChain represents cache writes as generic and TTL-specific categories.
    Providers must supply reported latency separately; caller timing is not
    inference latency.
    """

    metrics: ModelUsage = {}
    if usage:
        details = usage.get("input_token_details") or {}
        metrics = {
            "input_tokens": normalize_token_count(usage["input_tokens"]),
            "output_tokens": normalize_token_count(usage["output_tokens"]),
            "total_tokens": normalize_token_count(usage["total_tokens"]),
            "cache_read_tokens": normalize_token_count(details.get("cache_read", 0)),
            "cache_write_tokens": sum(normalize_token_count(details.get(key, 0)) for key in (
                "cache_creation", "ephemeral_5m_input_tokens", "ephemeral_1h_input_tokens",
            )),
        }
    if model_latency_ms is not None:
        metrics["model_latency_ms"] = model_latency_ms
    if cost is not None:
        metrics["cost"] = cost
    return MODEL_USAGE_ADAPTER.validate_python(metrics) if metrics else None


def normalize_latency_ms(value: object) -> int | None:
    """Normalize reported millisecond latency, without fabricating missing data."""

    if value is None:
        return None
    total = 0
    for item in value if isinstance(value, list) else [value]:
        if (
            isinstance(item, bool) or not isinstance(item, (int, float))
            or not math.isfinite(item) or item < 0
        ):
            raise ValueError("Provider latency must contain nonnegative finite milliseconds.")
        total += int(item)
    return total


def openai_usage_metadata(value: object) -> UsageMetadata | None:
    """Normalize OpenAI-style token counts, including cache-read/write details."""

    if value is None:
        return None
    if not isinstance(value, Mapping) or not all(
        key in value for key in ("prompt_tokens", "completion_tokens", "total_tokens")
    ):
        raise ValueError("Invalid OpenAI-style response usage.")
    usage = UsageMetadata(
        input_tokens=normalize_token_count(value["prompt_tokens"]),
        output_tokens=normalize_token_count(value["completion_tokens"]),
        total_tokens=normalize_token_count(value["total_tokens"]),
    )
    details = value.get("prompt_tokens_details")
    if details is not None:
        if not isinstance(details, Mapping):
            raise ValueError("Invalid OpenAI-style cache usage.")
        cache: InputTokenDetails = {}
        if "cached_tokens" in details:
            cache["cache_read"] = normalize_token_count(details["cached_tokens"])
        if "cache_write_tokens" in details:
            cache["cache_creation"] = normalize_token_count(details["cache_write_tokens"])
        if cache:
            usage["input_token_details"] = cache
    return usage


def normalize_token_count(value: object) -> int:
    """Accept nonnegative counts, including integral floats emitted by OpenRouter."""

    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(value) or value < 0 or int(value) != value
    ):
        raise ValueError("Token counts must be nonnegative integers.")
    return int(value)
