"""Stable, provider-neutral errors with safe diagnostic fields."""

import math
from collections.abc import Mapping
from types import MappingProxyType

from pydantic import ValidationError

from provider.usage import ModelUsage, MODEL_USAGE_ADAPTER

_SAFE_DIAGNOSTIC_KEYS = frozenset(
    {
        "attempts",
        "endpoint_host",
        "exception_type",
        "region",
        "request_id",
        "service",
        "status_code",
    }
)


def _safe_diagnostics(
    diagnostics: Mapping[str, object] | None,
) -> Mapping[str, str | int | float | bool | None]:
    """Validate diagnostic fields and return an immutable copy.

    Only allowlisted keys and scalar values are accepted; floats must be
    finite. String contents are not redacted, so callers must omit secrets
    and raw provider responses.

    Args:
        diagnostics: Diagnostic fields, or None for no diagnostics.

    Returns:
        An immutable mapping of validated fields, empty when input is None.

    Raises:
        ValueError: A key is unsupported or a value is not a valid scalar.
    """
    values = diagnostics or {}
    safe: dict[str, str | int | float | bool | None] = {}
    for key, value in values.items():
        if key not in _SAFE_DIAGNOSTIC_KEYS:
            raise ValueError(f"Unsupported provider diagnostic field {key!r}.")
        if value is not None and not isinstance(value, (str, int, float, bool)):
            raise ValueError("Provider diagnostics must contain safe scalar values.")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("Provider diagnostics must contain finite numbers.")
        safe[key] = value
    return MappingProxyType(safe)


def _safe_usage(usage: Mapping[str, object] | None) -> ModelUsage | None:
    """Validate the canonical provider usage record when supplied.

    Args:
        usage: Numeric usage metrics, or None when usage is unavailable.

    Returns:
        A detached record of validated metrics, or None for absent usage.

    Raises:
        ValueError: A metric name or numeric value is invalid.
    """
    if usage is None:
        return None
    try:
        return MODEL_USAGE_ADAPTER.validate_python(usage)
    except ValidationError as error:
        raise ValueError("Provider usage must contain nonnegative numeric values in ModelUsage fields.") from error


class ProviderError(RuntimeError):
    """A normalized error raised at the provider boundary."""

    code = "provider_error"

    def __init__(
        self,
        message: str,
        *,
        provider: str | None = None,
        model_id: str | None = None,
        retryable: bool = False,
        diagnostics: Mapping[str, object] | None = None,
        usage: Mapping[str, object] | None = None,
        response_id: str | None = None,
    ) -> None:
        """Initialize an error with validated attribution and diagnostic data.

        Args:
            message: Caller-sanitized description of the failure.
            provider: Optional nonblank provider identity.
            model_id: Optional nonblank configured model identity.
            retryable: Whether the caller may retry the failed operation.
            diagnostics: Allowlisted scalar fields without secrets or raw
                provider responses.
            usage: Optional canonical ModelUsage metrics.
            response_id: Optional nonblank provider response identifier.

        Raises:
            ValueError: Attribution, retryability, diagnostics, or usage fails
                validation.
        """
        super().__init__(message)
        if provider is not None and (
            not isinstance(provider, str) or not provider.strip()
        ):
            raise ValueError("provider must be nonempty when supplied.")
        if model_id is not None and (
            not isinstance(model_id, str) or not model_id.strip()
        ):
            raise ValueError("model_id must be nonempty when supplied.")
        if response_id is not None and (
            not isinstance(response_id, str) or not response_id.strip()
        ):
            raise ValueError("response_id must be nonempty when supplied.")
        if not isinstance(retryable, bool):
            raise ValueError("retryable must be a boolean.")
        self.provider = provider
        self.model_id = model_id
        self.retryable = retryable
        self.diagnostics = _safe_diagnostics(diagnostics)
        self._usage = _safe_usage(usage)
        self.response_id = response_id

    @property
    def usage(self) -> ModelUsage | None:
        """Return JSON-safe usage without exposing the validated stored mapping."""

        return self._usage.copy() if self._usage is not None else None

    @usage.setter
    def usage(self, value: Mapping[str, object] | None) -> None:
        """Validate and replace usage metrics, or clear them when given None.

        Raises:
            ValueError: A metric name or numeric value is invalid.
        """
        self._usage = _safe_usage(value)


class ProviderConfigurationError(ProviderError):
    """A provider configuration or model selection is invalid."""

    code = "configuration_error"

    def __init__(
        self,
        message: str,
        *,
        provider: str | None = None,
        model_id: str | None = None,
        diagnostics: Mapping[str, object] | None = None,
    ) -> None:
        """Initialize a nonretryable configuration error with safe attribution.

        Raises:
            ValueError: An identity or diagnostic field fails validation.
        """
        super().__init__(
            message,
            provider=provider,
            model_id=model_id,
            retryable=False,
            diagnostics=diagnostics,
        )


class ProviderUnavailableError(ProviderError):
    """A selected provider cannot be initialized or reached."""

    code = "provider_unavailable"


class ProviderInvocationError(ProviderError):
    """A terminal model request failed at a provider boundary."""

    code = "provider_invocation"
