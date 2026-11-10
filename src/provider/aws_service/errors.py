"""Normalize AWS SDK failures without exposing response bodies or credentials."""

from collections.abc import Generator
from contextlib import contextmanager

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectionError,
    HTTPClientError,
)

from provider.errors import ProviderInvocationError

_RETRYABLE_CODES = frozenset({
    "ThrottlingException", "TooManyRequestsException", "ModelNotReadyException",
    "ServiceUnavailable", "ServiceUnavailableException", "InternalServerException",
    "InternalFailure", "ModelTimeoutException",
})


@contextmanager
def aws_invocation_errors(provider: str, model_id: str) -> Generator[None, None, None]:
    """Translate only SDK exceptions; leave caller and output-validation bugs alone."""

    try:
        yield
    except (BotoCoreError, ClientError) as error:
        diagnostics: dict[str, object] = {"exception_type": type(error).__name__}
        retryable = isinstance(error, (ConnectionError, HTTPClientError))
        if isinstance(error, ClientError):
            metadata = error.response.get("ResponseMetadata", {})
            status = metadata.get("HTTPStatusCode")
            if isinstance(status, int):
                diagnostics["status_code"] = status
            request_id = metadata.get("RequestId")
            if isinstance(request_id, str):
                diagnostics["request_id"] = request_id
            code = error.response.get("Error", {}).get("Code")
            retryable = (
                code in _RETRYABLE_CODES
                or status in {408, 429}
                or isinstance(status, int) and status >= 500
            )
        raise ProviderInvocationError(
            "AWS model request failed.",
            provider=provider,
            model_id=model_id,
            retryable=retryable,
            diagnostics=diagnostics,
        ) from error
