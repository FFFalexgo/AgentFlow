"""Deterministic provider-neutral parsing of the existing model TOML."""

import os
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import cast

from dotenv import load_dotenv

from provider.contracts import (
    FrozenJSONValue,
    ModelSelection,
    ProviderKind,
    SUPPORTED_PROVIDERS,
    freeze_json_mapping,
    thaw_json_value,
)
from provider.errors import ProviderConfigurationError, ProviderUnavailableError

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AWS_CONFIG = _PROJECT_ROOT / "config" / "aws.toml"
DEFAULT_AGENT_CONFIG = _PROJECT_ROOT / "config" / "agents.toml"
DEFAULT_PROVIDER_CONFIG = DEFAULT_AGENT_CONFIG
DEFAULT_ENV_FILE = _PROJECT_ROOT / ".env"
_PROVIDER_PARAMETER_ALLOWLISTS = {
    "codex": frozenset({"reasoning_effort"}),
    "openrouter": frozenset({"reasoning_effort"}),
}
UNSET_KEY = "unset"


def merge_model_entry(
    base: Mapping[str, object] | None,
    entry: Mapping[str, object],
    *,
    where: str,
) -> dict[str, object]:
    """Layer one model table over an optional base table.

    Keys in `entry` replace the base's. `entry["unset"]` lists inherited
    parameters to remove; naming one the base lacks is an error so typos fail.
    The provider cannot change. Used for profile entries over `[models]` and
    for benchmark overrides over a profile entry.

    Raises:
        ValueError: The entry is malformed, or conflicts with its base.
    """
    entry = dict(entry)
    unset = entry.pop(UNSET_KEY, [])
    if not isinstance(unset, list) or any(not isinstance(key, str) for key in unset):
        raise ValueError(f"{where}: {UNSET_KEY} must be a list of parameter names.")
    if {"model_id", "endpoint_name"} & entry.keys():
        raise ValueError(f"{where}: gets its identity from its table key.")
    if unset and base is None:
        raise ValueError(f"{where}: {UNSET_KEY} needs a base definition in [models].")
    merged = dict(base or {})
    if "provider" in entry and "provider" in merged and entry["provider"] != merged["provider"]:
        raise ValueError(f"{where}: provider cannot differ from the base definition.")
    for key in unset:
        if key == "provider" or key not in merged:
            raise ValueError(f"{where}: cannot unset {key!r}; the base does not set it.")
        if key in entry:
            raise ValueError(f"{where}: {key!r} is both set and unset.")
        del merged[key]
    merged.update(entry)
    return merged


def expand_agent_models(document: Mapping[str, object]) -> dict[str, object]:
    """Return the `[agents]` tables with each model entry merged over its `[models]` base.

    A profile entry may be empty (inherit everything), override some
    parameters, or `unset` some. Entries without a base must be complete, as
    before. Non-table values pass through for the caller to reject.

    Raises:
        ValueError: `[models]` or an entry is malformed.
    """
    agents = document["agents"]
    base = document.get("models", {})
    if not isinstance(base, dict) or any(not isinstance(value, dict) for value in base.values()):
        raise ValueError("[models] must contain one table per model.")
    if not isinstance(agents, dict):
        return agents
    expanded: dict[str, object] = {}
    for name, profile in agents.items():
        entries = profile.get("models") if isinstance(profile, dict) else None
        if isinstance(entries, dict):
            profile = {
                **profile,
                "models": {
                    model_id: (
                        merge_model_entry(
                            base.get(model_id), entry, where=f"agents.{name}.models.{model_id}",
                        ) if isinstance(entry, dict) else entry
                    )
                    for model_id, entry in entries.items()
                },
            }
        expanded[name] = profile
    return expanded


def override_model_spec(
    spec: "ModelSpec", override: Mapping[str, object], *, where: str,
) -> "ModelSpec":
    """Return `spec` with a benchmark-level override table applied.

    Raises:
        ProviderConfigurationError: The override is malformed or invalid.
    """
    try:
        merged = merge_model_entry(
            {"provider": spec.provider, **thaw_json_value(spec.parameters)},
            override,
            where=where,
        )
        provider = merged.pop("provider")
        return ModelSpec(provider=provider, model_id=spec.model_id, parameters=merged)
    except ValueError as error:
        raise ProviderConfigurationError(str(error)) from error


def load_provider_environment() -> None:
    """Load local environment defaults once before this service opens sessions."""

    load_dotenv(DEFAULT_ENV_FILE, override=False)


def load_openrouter_api_key() -> str:
    """Read selected-provider credentials without putting them in model metadata."""

    key = os.getenv("OPENROUTER_API_KEY") or os.getenv("OPEN_ROUTER_APIKEY")
    if not key:
        raise ProviderUnavailableError(
            "OPENROUTER_API_KEY or OPEN_ROUTER_APIKEY is required.",
            provider="openrouter",
        )
    return key


@dataclass(frozen=True)
class ModelSpec:
    """One configured model entry; the TOML table key is its identity."""

    provider: ProviderKind
    model_id: str
    parameters: Mapping[str, FrozenJSONValue]

    def __post_init__(self) -> None:
        """Validate model identity and freeze inference parameters.

        Raises:
            ValueError: The provider, model ID, or parameter values are invalid.
            ProviderConfigurationError: The provider does not accept a parameter name.
        """
        if self.provider not in SUPPORTED_PROVIDERS:
            raise ValueError(f"provider must be one of {SUPPORTED_PROVIDERS}.")
        if not isinstance(self.model_id, str) or not self.model_id.strip():
            raise ValueError("model_id must be a nonempty string.")
        object.__setattr__(
            self,
            "parameters",
            freeze_json_mapping(
                self.parameters,
                field_name="model parameters",
                reject_unsafe_keys=True,
            ),
        )
        allowed = _PROVIDER_PARAMETER_ALLOWLISTS.get(self.provider)
        if allowed is not None and self.parameters.keys() - allowed:
            raise ProviderConfigurationError(
                f"Model {self.model_id!r} has unsupported {self.provider} parameters."
            )


@dataclass(frozen=True)
class ModelProfile:
    """Configured default and model entries for one [agents.<profile>] table."""

    default_model: str
    models: Mapping[str, ModelSpec]

    def __post_init__(self) -> None:
        """Validate keyed model entries and freeze the profile's model mapping.

        Raises:
            ValueError: Entries are invalid or the default is not configured.
        """
        if not isinstance(self.default_model, str) or not self.default_model.strip():
            raise ValueError("default_model must be a nonempty string.")
        if not isinstance(self.models, Mapping) or not self.models:
            raise ValueError("models must be a nonempty mapping.")
        if self.default_model not in self.models:
            raise ValueError("default_model must name a configured model.")
        if any(
            not isinstance(model_id, str)
            or not model_id.strip()
            or not isinstance(model, ModelSpec)
            or model.model_id != model_id
            for model_id, model in self.models.items()
        ):
            raise ValueError(
                "model entries must use their configured identity as the key."
            )
        object.__setattr__(self, "models", MappingProxyType(dict(self.models)))


@dataclass(frozen=True)
class ProviderConfig:
    """Immutable snapshot of the configured model profiles."""

    profiles: Mapping[str, ModelProfile]

    def __post_init__(self) -> None:
        """Freeze validated profiles.

        An empty catalog is valid: such a config resolves explicit specs only.

        Raises:
            ValueError: Profiles are not a mapping or contain invalid definitions.
        """
        if not isinstance(self.profiles, Mapping):
            raise ValueError("profiles must be a mapping.")
        if any(
            not isinstance(name, str)
            or not name.strip()
            or not isinstance(profile, ModelProfile)
            for name, profile in self.profiles.items()
        ):
            raise ValueError("profiles must have nonempty names and valid definitions.")
        object.__setattr__(
            self,
            "profiles",
            MappingProxyType(dict(self.profiles)),
        )

    def resolve(self, selection: ModelSelection | ModelSpec) -> ModelSpec:
        """Resolve a configured selection, or return an explicit spec as given."""

        if isinstance(selection, ModelSpec):
            return selection
        if not isinstance(selection, ModelSelection):
            raise ProviderConfigurationError(
                "selection must be a ModelSelection or ModelSpec."
            )
        try:
            profile = self.profiles[selection.profile]
        except KeyError as error:
            raise ProviderConfigurationError(
                f"Unknown model profile {selection.profile!r}."
            ) from error
        model_id = (
            profile.default_model
            if selection.model_id is None
            else selection.model_id
        )
        try:
            return profile.models[model_id]
        except KeyError as error:
            raise ProviderConfigurationError(
                f"Profile {selection.profile!r} has no configured model {model_id!r}."
            ) from error


def load_provider_config(
    config_path: str | Path = DEFAULT_PROVIDER_CONFIG,
) -> ProviderConfig:
    """Load every configured model without touching connection/credential files."""

    path = Path(config_path)
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise ProviderConfigurationError(
            "Cannot load provider model TOML configuration."
        ) from error

    raw_profiles = document.get("agents")
    if not isinstance(raw_profiles, dict) or not raw_profiles:
        raise ProviderConfigurationError(
            "Provider configuration requires [agents] profiles."
        )
    try:
        raw_profiles = expand_agent_models(document)
    except ValueError as error:
        raise ProviderConfigurationError(str(error)) from error
    profiles: dict[str, ModelProfile] = {}
    for profile_name, raw_profile in raw_profiles.items():
        if not isinstance(profile_name, str) or not profile_name.strip():
            raise ProviderConfigurationError("Profile names must be nonempty strings.")
        if not isinstance(raw_profile, dict):
            raise ProviderConfigurationError(
                f"Profile {profile_name!r} must be a TOML table."
            )
        profiles[profile_name] = _parse_profile(profile_name, raw_profile)

    return ProviderConfig(profiles=profiles)


def _parse_profile(name: str, raw_profile: dict[str, object]) -> ModelProfile:
    """Parse a TOML profile and verify its default names a configured model.

    Raises:
        ProviderConfigurationError: The profile or a model entry is invalid.
    """
    default_model = raw_profile.get("model")
    if not isinstance(default_model, str) or not default_model.strip():
        raise ProviderConfigurationError(
            f"Profile {name!r} requires a nonempty default model."
        )
    raw_models = raw_profile.get("models")
    if not isinstance(raw_models, dict) or not raw_models:
        raise ProviderConfigurationError(
            f"Profile {name!r} requires a nonempty models table."
        )

    models: dict[str, ModelSpec] = {}
    for model_id, raw_model in raw_models.items():
        if not isinstance(model_id, str) or not model_id.strip():
            raise ProviderConfigurationError(
                f"Profile {name!r} has an empty model identity."
            )
        if not isinstance(raw_model, dict):
            raise ProviderConfigurationError(
                f"Profile {name!r} model entries must be TOML tables."
            )
        models[model_id] = _parse_model(name, model_id, raw_model)
    if default_model not in models:
        raise ProviderConfigurationError(
            f"Profile {name!r} default model {default_model!r} is not configured."
        )
    return ModelProfile(default_model=default_model, models=models)


def _parse_model(
    profile: str,
    model_id: str,
    raw_model: dict[str, object],
) -> ModelSpec:
    """Parse a model table using its key as the sole model identity.

    Validate provider-specific parameter names and reject reserved or
    sensitive keys before constructing an immutable model specification.

    Raises:
        ProviderConfigurationError: The provider or parameters are invalid.
    """
    provider = raw_model.get("provider")
    if not isinstance(provider, str) or provider not in SUPPORTED_PROVIDERS:
        raise ProviderConfigurationError(
            f"Model {model_id!r} in profile {profile!r} provider must be one "
            f"of {SUPPORTED_PROVIDERS}."
        )
    if {"model_id", "endpoint_name"} & raw_model.keys():
        raise ProviderConfigurationError(
            f"Model {model_id!r} in profile {profile!r} gets its identity from "
            "its table key."
        )

    parameters = {key: value for key, value in raw_model.items() if key != "provider"}
    try:
        frozen_parameters = freeze_json_mapping(
            parameters,
            field_name="model parameters",
            reject_unsafe_keys=True,
        )
    except ValueError as error:
        raise ProviderConfigurationError(
            f"Model {model_id!r} in profile {profile!r} has invalid parameters."
        ) from error

    return ModelSpec(
        provider=cast(ProviderKind, provider),
        model_id=model_id,
        parameters=frozen_parameters,
    )


def validate_selections(
    config: ProviderConfig,
    selections: Sequence[ModelSelection | ModelSpec],
) -> None:
    """Validate a planned set of selections without loading optional providers."""

    for selection in selections:
        config.resolve(selection)
