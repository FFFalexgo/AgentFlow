"""Provider-neutral types shared by configuration and model consumers."""

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING, Annotated, Any, Literal, TypeAlias

from langchain_core.callbacks.base import BaseCallbackManager
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    PlainSerializer,
    ValidationInfo,
    field_validator,
)

if TYPE_CHECKING:
    from provider.telemetry import ModelUsageRecorder, UsageTotals

ProviderKind: TypeAlias = Literal["bedrock", "sagemaker", "openrouter", "codex"]
SUPPORTED_PROVIDERS = ("bedrock", "sagemaker", "openrouter", "codex")
ModelRole: TypeAlias = Literal["agent", "hook", "others"]
MODEL_ROLES = ("agent", "hook", "others")

type FrozenJSONValue = (
    None
    | bool
    | int
    | float
    | str
    | tuple[FrozenJSONValue, ...]
    | Mapping[str, FrozenJSONValue]
)

_UNSAFE_PARAMETER_KEYS = frozenset(
    {
        "access_key",
        "access_token",
        "api_key",
        "apikey",
        "authorization",
        "aws_access_key_id",
        "aws_ca_bundle",
        "aws_default_region",
        "aws_profile",
        "aws_secret_access_key",
        "aws_session_token",
        "base_url",
        "bedrock_runtime_endpoint_url",
        "bedrock_runtime_region",
        "client",
        "client_config",
        "client_kwargs",
        "connect_timeout",
        "credential",
        "credentials",
        "credential_source",
        "endpoint_name",
        "endpoint_host",
        "endpoint_url",
        "max_attempts",
        "model",
        "model_id",
        "password",
        "profile",
        "read_timeout",
        "provider",
        "region",
        "region_name",
        "retry_mode",
        "secret",
        "secret_key",
        "sagemaker_runtime_endpoint_url",
        "sagemaker_runtime_region",
        "session",
        "session_token",
        "token",
    }
)
_SENSITIVE_PARAMETER_SEGMENTS = frozenset(
    {"credential", "credentials", "password", "secret", "token"}
)


def _freeze_json_value(
    value: object,
    *,
    field_name: str,
    reject_unsafe_keys: bool = False,
) -> FrozenJSONValue:
    """Validate and recursively copy a value into immutable JSON containers.

    Args:
        value: JSON-compatible scalar, mapping, or sequence to freeze.
        field_name: Field label used in validation errors.
        reject_unsafe_keys: Reject reserved and sensitive mapping keys at
            every nesting level. String values are not redacted.

    Returns:
        The validated scalar, immutable mapping, or tuple.

    Raises:
        ValueError: A value is unsupported, a number is nonfinite, or a
            mapping key is invalid.
    """
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{field_name} must contain finite JSON numbers.")
        return value
    if isinstance(value, Mapping):
        frozen: dict[str, FrozenJSONValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{field_name} keys must be strings.")
            normalized_key = key.lower().replace("-", "_")
            if reject_unsafe_keys and (
                normalized_key in _UNSAFE_PARAMETER_KEYS
                or bool(
                    _SENSITIVE_PARAMETER_SEGMENTS
                    & set(normalized_key.split("_"))
                )
                or "api_key" in normalized_key
                or "access_key" in normalized_key
            ):
                raise ValueError(f"{field_name} contains a reserved or sensitive key.")
            frozen[key] = _freeze_json_value(
                item,
                field_name=field_name,
                reject_unsafe_keys=reject_unsafe_keys,
            )
        return MappingProxyType(frozen)
    if isinstance(value, (list, tuple)):
        return tuple(
            _freeze_json_value(
                item,
                field_name=field_name,
                reject_unsafe_keys=reject_unsafe_keys,
            )
            for item in value
        )
    raise ValueError(f"{field_name} must contain JSON-compatible values.")


def freeze_json_mapping(
    value: Mapping[str, object],
    *,
    field_name: str,
    reject_unsafe_keys: bool = False,
) -> Mapping[str, FrozenJSONValue]:
    """Return a deeply immutable JSON mapping using the supplied key policy.

    Raises:
        ValueError: The input is not a mapping or fails JSON validation.
    """
    frozen = _freeze_json_value(
        value,
        field_name=field_name,
        reject_unsafe_keys=reject_unsafe_keys,
    )
    if not isinstance(frozen, Mapping):
        raise ValueError(f"{field_name} must be a mapping.")
    return frozen


def thaw_json_value(value: FrozenJSONValue) -> object:
    """Copy frozen JSON containers into serializable dictionaries and lists."""

    if isinstance(value, Mapping):
        return {key: thaw_json_value(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [thaw_json_value(item) for item in value]
    return value


def validate_model_parameters(parameters: Mapping[str, object]) -> Mapping[str, FrozenJSONValue]:
    """Validate and freeze non-secret model settings for attribution."""

    return freeze_json_mapping(parameters, field_name="parameters", reject_unsafe_keys=True)


def _nonempty_identity(value: str, field_name: str) -> None:
    """Raise ValueError unless the named identity is a nonblank string."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a nonempty string.")


@dataclass(frozen=True)
class ModelSelection:
    """A configured model and one of its aliases; the base config is never selected directly."""

    model: str
    alias: str

    def __post_init__(self) -> None:
        """Validate the model and alias as nonblank strings."""

        _nonempty_identity(self.model, "model")
        _nonempty_identity(self.alias, "alias")


class ModelMetadata(BaseModel):
    """Safe, immutable attribution for one model handle; alias is None for explicit specs.

    Serialize with ``model_dump(mode="json")``; add ``exclude_none=True`` for history records.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    alias: str | None
    model_id: str
    provider: ProviderKind
    parameters: Annotated[
        Mapping[str, Any],
        AfterValidator(validate_model_parameters),
        PlainSerializer(thaw_json_value),
    ]
    region: str | None

    @field_validator("alias", "model_id", "region")
    @classmethod
    def _nonblank(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is not None:
            _nonempty_identity(value, info.field_name)
        return value


@dataclass(frozen=True)
class ModelHandle:
    """A model with safe metadata and automatically attached live telemetry."""

    model: BaseChatModel
    metadata: ModelMetadata
    telemetry: "ModelUsageRecorder" = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        from provider.telemetry import ModelUsageRecorder

        recorder = ModelUsageRecorder()
        callbacks = self.model.callbacks
        if isinstance(callbacks, BaseCallbackManager):
            callbacks = callbacks.copy()
            callbacks.add_handler(recorder, inherit=False)
        else:
            callbacks = [*(callbacks or []), recorder]
        self.model.callbacks = callbacks
        object.__setattr__(self, "telemetry", recorder)

    @property
    def usage(self) -> "UsageTotals | None":
        """Return aggregate usage, or null until a call has finished."""

        return self.telemetry.snapshot()
