"""Deterministic provider-neutral parsing of the existing model TOML."""

import os
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import cast

from dotenv import load_dotenv

from provider.contracts import (
    FrozenJSONValue,
    MODEL_ROLES,
    ModelRole,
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
ALIASES_KEY = "aliases"


def _model_label(model_id: str, alias: str | None = None) -> str:
    return f"Model {model_id!r}" if alias is None else f"Alias {alias!r} of model {model_id!r}"


def merge_model_entry(
    base: Mapping[str, object],
    entry: Mapping[str, object],
    *,
    model_id: str,
    alias: str,
) -> dict[str, object]:
    """Layer an alias table over its model's base table.

    Keys in `entry` replace the base's. `entry["unset"]` lists inherited
    parameters to remove; naming one the base lacks is an error so typos fail.
    An entry cannot set or unset the provider.

    Raises:
        ValueError: The entry is malformed, or conflicts with its base.
    """
    where = _model_label(model_id, alias)
    entry = dict(entry)
    unset = entry.pop(UNSET_KEY, [])
    if not isinstance(unset, list) or any(not isinstance(key, str) for key in unset):
        raise ValueError(f"{where}: {UNSET_KEY} must be a list of parameter names.")
    if {"model_id", "endpoint_name"} & entry.keys():
        raise ValueError(f"{where}: gets its identity from its table key.")
    if "provider" in entry:
        raise ValueError(f"{where}: provider comes from the base definition.")
    merged = dict(base)
    for key in unset:
        if key == "provider" or key not in merged:
            raise ValueError(f"{where}: cannot unset {key!r}; the base does not set it.")
        if key in entry:
            raise ValueError(f"{where}: {key!r} is both set and unset.")
        del merged[key]
    merged.update(entry)
    return merged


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
class ModelEntry:
    """One configured model: its base config and the aliases that extend it."""

    base: ModelSpec
    aliases: Mapping[str, ModelSpec] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate that every alias spec shares the base identity and freeze the aliases.

        Raises:
            ValueError: The base or an alias is invalid.
        """
        if not isinstance(self.base, ModelSpec):
            raise ValueError("base must be a ModelSpec.")
        if any(
            not isinstance(alias, str)
            or not alias.strip()
            or not isinstance(spec, ModelSpec)
            or spec.model_id != self.base.model_id
            for alias, spec in self.aliases.items()
        ):
            raise ValueError("aliases must be named ModelSpecs of the base model.")
        object.__setattr__(self, "aliases", MappingProxyType(dict(self.aliases)))


@dataclass(frozen=True)
class ProviderConfig:
    """Immutable snapshot of the configured models and the per-role default selections."""

    models: Mapping[str, ModelEntry] # key is the model_id of the base model, value is the corresponding ModelEntry (model config + alias override)
    role_defaults: Mapping[ModelRole, ModelSelection] = field(default_factory=dict) # key is the role name, value is the default model selection (model + alias) for that role

    def __post_init__(self) -> None:
        """Freeze validated models and role defaults.

        An empty catalog is valid: such a config resolves explicit specs only.

        Raises:
            ValueError: Models or role defaults are invalid, or a default names an unconfigured model or alias.
        """
        if not isinstance(self.models, Mapping):
            raise ValueError("models must be a mapping.")
        if any(
            not isinstance(model_id, str)
            or not model_id.strip()
            or not isinstance(entry, ModelEntry)
            or entry.base.model_id != model_id
            for model_id, entry in self.models.items()
        ):
            raise ValueError("models must use their configured identity as the key.")
        if any(
            role not in MODEL_ROLES or not isinstance(selection, ModelSelection)
            for role, selection in self.role_defaults.items()
        ):
            raise ValueError(f"role_defaults must map roles {MODEL_ROLES} to model selections.")
        object.__setattr__(self, "models", MappingProxyType(dict(self.models)))
        object.__setattr__(self, "role_defaults", MappingProxyType(dict(self.role_defaults)))
        for role, selection in self.role_defaults.items():
            try:
                self.resolve(selection)
            except ProviderConfigurationError as error:
                raise ValueError(f"role_defaults.{role}: {error}") from error

    def resolve(self, selection: ModelSelection | ModelSpec) -> ModelSpec:
        """Resolve a configured selection, or return an explicit spec as given."""

        if isinstance(selection, ModelSpec):
            return selection
        if not isinstance(selection, ModelSelection):
            raise ProviderConfigurationError(
                "selection must be a ModelSelection or ModelSpec."
            )
        try:
            entry = self.models[selection.model]
        except KeyError as error:
            raise ProviderConfigurationError(
                f"Unknown model {selection.model!r}."
            ) from error
        try:
            return entry.aliases[selection.alias]
        except KeyError as error:
            raise ProviderConfigurationError(
                f"Model {selection.model!r} has no alias {selection.alias!r}."
            ) from error

    def default(self, role: ModelRole) -> ModelSelection:
        """Return the configured default selection for a role: agent, hook, or others."""

        try:
            return self.role_defaults[role]
        except KeyError as error:
            raise ProviderConfigurationError(
                f"No default model configured for role {role!r}; add it under [role_defaults]."
            ) from error

    def select(self, role: ModelRole, model: str, alias: str | None = None) -> ModelSelection:
        """Select a model for a role; an omitted alias is the role default's alias."""

        return ModelSelection(model, alias or self.default(role).alias)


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

    raw_models = document.get("models")
    if not isinstance(raw_models, dict) or not raw_models:
        raise ProviderConfigurationError(
            "Provider configuration requires [models] tables."
        )
    models: dict[str, ModelEntry] = {}
    for model_id, raw_model in raw_models.items():
        if not isinstance(model_id, str) or not model_id.strip():
            raise ProviderConfigurationError("Model identities must be nonempty strings.")
        if not isinstance(raw_model, dict):
            raise ProviderConfigurationError(f"Model {model_id!r} must be a TOML table.")
        models[model_id] = _parse_model_entry(model_id, raw_model)

    try:
        return ProviderConfig(
            models=models, role_defaults=_parse_role_defaults(document.get("role_defaults", {})),
        )
    except ValueError as error:
        raise ProviderConfigurationError(str(error)) from error


def _parse_role_defaults(raw_role_defaults: object) -> dict[ModelRole, ModelSelection]:
    """Parse `[role_defaults]`: each role maps to a table with `model` and `alias`.

    Raises:
        ProviderConfigurationError: A role is unknown or a default is malformed.
    """
    if not isinstance(raw_role_defaults, dict):
        raise ProviderConfigurationError("[role_defaults] must be a TOML table.")
    role_defaults: dict[ModelRole, ModelSelection] = {}
    for role, raw in raw_role_defaults.items():
        if role not in MODEL_ROLES:
            raise ProviderConfigurationError(f"role_defaults.{role}: role must be one of {MODEL_ROLES}.")
        if not isinstance(raw, dict) or raw.keys() - {"model", "alias"}:
            raise ProviderConfigurationError(
                f"role_defaults.{role} must be a table with only model and alias."
            )
        try:
            role_defaults[cast(ModelRole, role)] = ModelSelection(raw.get("model"), raw.get("alias"))
        except ValueError as error:
            raise ProviderConfigurationError(f"role_defaults.{role}: {error}") from error
    return role_defaults


def _parse_model_entry(model_id: str, raw_model: dict[str, object]) -> ModelEntry:
    """Parse a `[models."<id>"]` base table and its `aliases` sub-tables.

    Raises:
        ProviderConfigurationError: The base or an alias is invalid.
    """
    base_table = {key: value for key, value in raw_model.items() if key != ALIASES_KEY}
    base = _parse_model(model_id, base_table)
    raw_aliases = raw_model.get(ALIASES_KEY, {})
    if not isinstance(raw_aliases, dict) or any(
        not isinstance(alias, str) or not alias.strip() or not isinstance(table, dict)
        for alias, table in raw_aliases.items()
    ):
        raise ProviderConfigurationError(
            f"Model {model_id!r} aliases must be one nonempty-named table per alias."
        )
    aliases: dict[str, ModelSpec] = {}
    for alias, table in raw_aliases.items():
        try:
            merged = merge_model_entry(
                {"provider": base.provider, **thaw_json_value(base.parameters)},
                table,
                model_id=model_id,
                alias=alias,
            )
        except ValueError as error:
            raise ProviderConfigurationError(str(error)) from error
        aliases[alias] = _parse_model(model_id, merged, alias)
    return ModelEntry(base=base, aliases=aliases)


def _parse_model(
    model_id: str,
    raw_model: dict[str, object],
    alias: str | None = None,
) -> ModelSpec:
    """Parse a model table using its key as the sole model identity.

    Validate provider-specific parameter names and reject reserved or
    sensitive keys before constructing an immutable model specification.

    Raises:
        ProviderConfigurationError: The provider or parameters are invalid.
    """
    where = _model_label(model_id, alias)
    provider = raw_model.get("provider")
    if not isinstance(provider, str) or provider not in SUPPORTED_PROVIDERS:
        raise ProviderConfigurationError(
            f"{where}: provider must be one of {SUPPORTED_PROVIDERS}."
        )
    if {"model_id", "endpoint_name"} & raw_model.keys():
        raise ProviderConfigurationError(
            f"{where}: gets its identity from its table key."
        )

    parameters = {key: value for key, value in raw_model.items() if key != "provider"}
    try:
        frozen_parameters = freeze_json_mapping(
            parameters,
            field_name="model parameters",
            reject_unsafe_keys=True,
        )
    except ValueError as error:
        raise ProviderConfigurationError(f"{where}: invalid parameters.") from error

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
