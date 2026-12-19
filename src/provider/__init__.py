"""Public contracts and errors for model provider integrations."""

from provider.config import ModelEntry, ModelSpec
from provider.contracts import (
    ModelHandle,
    ModelMetadata,
    ModelRole,
    ModelSelection,
    ProviderKind,
)
from provider.errors import (
    ProviderConfigurationError,
    ProviderError,
    ProviderInvocationError,
    ProviderUnavailableError,
)
from provider.service import ModelProvider, ProviderSession
from provider.usage import ModelUsage

__all__ = [
    "ModelEntry",
    "ModelHandle",
    "ModelMetadata",
    "ModelProvider",
    "ModelRole",
    "ModelSelection",
    "ModelSpec",
    "ModelUsage",
    "ProviderConfigurationError",
    "ProviderError",
    "ProviderInvocationError",
    "ProviderKind",
    "ProviderSession",
    "ProviderUnavailableError",
]
