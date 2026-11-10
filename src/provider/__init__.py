"""Public contracts and errors for model provider integrations."""

from provider.config import ModelProfile, ModelSpec
from provider.contracts import (
    ModelHandle,
    ModelMetadata,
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
    "ModelHandle",
    "ModelMetadata",
    "ModelProfile",
    "ModelProvider",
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
