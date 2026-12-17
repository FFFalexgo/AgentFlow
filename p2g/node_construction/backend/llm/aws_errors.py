"""Turn AWS SDK failures into one short error without response bodies or credentials."""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    ConnectionError,
    HTTPClientError,
    NoCredentialsError,
    PartialCredentialsError,
    ProfileNotFound,
)

RETRYABLE_CODES = frozenset(
    {
        "ThrottlingException",
        "TooManyRequestsException",
        "ModelNotReadyException",
        "ServiceUnavailable",
        "ServiceUnavailableException",
        "InternalServerException",
        "InternalFailure",
        "ModelTimeoutException",
    }
)


SSO_ERRORS = frozenset(
    {
        "TokenRetrievalError",
        "SSOTokenLoadError",
        "UnauthorizedSSOTokenError",
        "LoginTokenLoadError",
        "NoAuthTokenError",
        "CredentialRetrievalError",
        "SSOError",
    }
)
BAD_KEY_CODES = frozenset(
    {"ExpiredToken", "ExpiredTokenException", "UnrecognizedClientException", "InvalidSignatureException", "InvalidClientTokenId"}
)


def credential_hint(error: Exception, code: str | None = None) -> str | None:
    """Tell the user how to fix a credential problem; only the profile name is ever mentioned."""

    profile = os.environ.get("AWS_PROFILE")
    login = f"aws sso login --profile {profile}" if profile else "aws sso login"
    if isinstance(error, ProfileNotFound):
        return f"The profile named by AWS_PROFILE does not exist; check ~/.aws/config or AWS_PROFILE ({profile or 'not set'})"
    if type(error).__name__ in SSO_ERRORS:
        return f"The SSO login has expired or does not exist; run `{login}` in a terminal and retry"
    if isinstance(error, (NoCredentialsError, PartialCredentialsError)):
        return f"No usable credentials found: run `{login}`, or set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY in the repo-root .env"
    if code in BAD_KEY_CODES:
        return f"Credentials are expired or invalid: keys in the environment or .env take priority over SSO; update or remove them, or run `{login}`"
    return None


class AWSInvocationError(RuntimeError):
    """A Bedrock call failed; `diagnostics` holds only non-secret details."""

    def __init__(self, model_id: str, retryable: bool, diagnostics: dict[str, Any], hint: str | None = None) -> None:
        self.model_id = model_id
        self.hint = hint
        self.retryable = retryable
        self.diagnostics = diagnostics
        details = ", ".join(
            [
                str(diagnostics["exception_type"]),
                *(f"{key}={diagnostics[key]}" for key in ("code", "status_code", "request_id") if key in diagnostics),
                "retryable" if retryable else "not retryable",
            ]
        )
        super().__init__(f"AWS call failed ({details}), model {model_id}" + (f". {hint}" if hint else ""))


@contextmanager
def aws_invocation_errors(model_id: str) -> Generator[None, None, None]:
    """Translate only SDK exceptions; caller and output-validation errors pass through."""

    try:
        yield
    except (BotoCoreError, ClientError) as error:
        diagnostics: dict[str, Any] = {"exception_type": type(error).__name__}
        code: str | None = None
        retryable = isinstance(error, (ConnectionError, HTTPClientError))
        if isinstance(error, ClientError):
            metadata = error.response.get("ResponseMetadata", {})
            status = metadata.get("HTTPStatusCode")
            code = error.response.get("Error", {}).get("Code")
            if isinstance(code, str):
                diagnostics["code"] = code
            else:
                code = None
            if isinstance(status, int):
                diagnostics["status_code"] = status
            request_id = metadata.get("RequestId")
            if isinstance(request_id, str):
                diagnostics["request_id"] = request_id
            retryable = code in RETRYABLE_CODES or status in {408, 429} or (isinstance(status, int) and status >= 500)
        raise AWSInvocationError(model_id, retryable, diagnostics, credential_hint(error, code)) from error


class GuardedModel:
    """Wraps a chat model so that `invoke` raises AWSInvocationError for SDK failures."""

    def __init__(self, model: Any, model_id: str) -> None:
        self._model = model
        self.model_id = model_id

    def invoke(self, messages: Any) -> Any:
        with aws_invocation_errors(self.model_id):
            return self._model.invoke(messages)
