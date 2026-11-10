"""Deep Agents identity lookup, shared settings, and conflict-safe registration."""

from collections.abc import Mapping
from threading import Lock

from deepagents import GeneralPurposeSubagentProfile, HarnessProfile
from deepagents import register_harness_profile as _register
from langchain_core.language_models import BaseChatModel

from executor.settings import EXCLUDED_HARNESS_TOOLS
from provider import ProviderConfigurationError

EXECUTOR_HARNESS = HarnessProfile(
    excluded_tools=EXCLUDED_HARNESS_TOOLS,
    general_purpose_subagent=GeneralPurposeSubagentProfile(enabled=False),
)

_lock = Lock()
_policies: dict[str, HarnessProfile] = {}


def harness_profile_key(model: BaseChatModel) -> str:
    """Return the provider identity used by Deep Agents for this model."""

    try:
        parameters = model._get_ls_params()
    except (AttributeError, TypeError, NotImplementedError):
        return type(model).__name__
    provider = parameters.get("ls_provider") if isinstance(parameters, Mapping) else None
    return provider if isinstance(provider, str) and provider else type(model).__name__


def register_harness_profile(key: str, profile: HarnessProfile) -> None:
    """Reject conflicting caller policies instead of merging over another flow."""

    with _lock:
        previous = _policies.get(key)
        if previous is not None and previous != profile:
            raise ProviderConfigurationError(
                f"Incompatible caller harness policy for {key!r}."
            )
        if previous is None:
            _register(key, profile)
            _policies[key] = profile
