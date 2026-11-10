"""Stable provider error fields."""

import json

import pytest
from pydantic import JsonValue, TypeAdapter

from provider import (
    ProviderConfigurationError,
    ProviderError,
    ProviderInvocationError,
    ProviderUnavailableError,
)


def test_provider_error_subclasses_expose_stable_safe_fields() -> None:
    configuration_error = ProviderConfigurationError(
        "Invalid model selection.",
        provider="bedrock",
        model_id="model-x",
    )
    unavailable_error = ProviderUnavailableError(
        "Provider is unavailable.",
        provider="sagemaker",
        retryable=True,
        diagnostics={"region": "us-east-1", "status_code": 503},
    )
    invocation_error = ProviderInvocationError(
        "Invocation failed.",
        provider="openrouter",
        model_id="model-y",
        diagnostics={"exception_type": "TimeoutError"},
        usage={"input_tokens": 12, "output_tokens": 3},
        response_id="response-1",
    )

    assert configuration_error.code == "configuration_error"
    assert configuration_error.retryable is False
    assert unavailable_error.code == "provider_unavailable"
    assert unavailable_error.retryable is True
    assert invocation_error.code == "provider_invocation"
    assert invocation_error.usage == {"input_tokens": 12, "output_tokens": 3}
    assert invocation_error.response_id == "response-1"
    with pytest.raises(TypeError):
        unavailable_error.diagnostics["region"] = "us-west-2"  # type: ignore[index]


def test_provider_error_rejects_unallowlisted_diagnostics_and_invalid_usage() -> None:
    with pytest.raises(ValueError, match="Unsupported provider diagnostic"):
        ProviderError("failure", diagnostics={"raw_response": "private"})
    with pytest.raises(ValueError, match="nonnegative numeric"):
        ProviderError("failure", usage={"input_tokens": -1})


def test_usage_is_a_detached_json_safe_copy_for_existing_consumer_diagnostics() -> None:
    error = ProviderInvocationError("failure", usage={"input_tokens": 12})
    usage = error.usage
    assert usage is not None
    usage["input_tokens"] = 0
    assert error.usage == {"input_tokens": 12}
    diagnostics = TypeAdapter(dict[str, JsonValue]).validate_python({"usage": error.usage})
    assert json.loads(json.dumps(diagnostics)) == {"usage": {"input_tokens": 12}}
    error.usage = {"input_tokens": 14}
    assert error.usage == {"input_tokens": 14}
    with pytest.raises(ValueError, match="nonnegative numeric"):
        error.usage = {"input_tokens": -1}
