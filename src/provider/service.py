"""Lazy model resolution and execution-bounded provider resource ownership."""

import importlib
import os
from collections.abc import Generator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import replace
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Any

from httpx import TransportError
from pydantic import SecretStr, ValidationError

from provider.config import (
    DEFAULT_AWS_CONFIG,
    DEFAULT_PROVIDER_CONFIG,
    ModelProfile,
    ModelSpec,
    ProviderConfig,
    load_openrouter_api_key,
    load_provider_config,
    load_provider_environment,
    override_model_spec,
    validate_selections,
)
from provider.contracts import (
    ModelHandle,
    ModelMetadata,
    ModelSelection,
    thaw_json_value,
)
from provider.errors import (
    ProviderConfigurationError,
    ProviderError,
    ProviderUnavailableError,
)
from provider.telemetry import UsageTotals

if TYPE_CHECKING:
    from asyncio import AbstractEventLoop
    from openrouter import OpenRouter

    from provider.aws_service.settings import AWSSettings
    from provider.codex_provider.model import CodexClientPool

_OPTIONAL_DEPENDENCIES = {
    "openrouter": frozenset({"langchain_openrouter", "openrouter"}),
    "codex": frozenset({"openai_codex"}),
}


class ModelProvider:
    """Load a configuration snapshot and open independent, initially empty sessions."""

    def __init__(
        self,
        config_path: str | Path | None = DEFAULT_PROVIDER_CONFIG,
        *,
        profiles: Mapping[str, ModelProfile] | None = None,
        aws_config_path: str | Path | None = DEFAULT_AWS_CONFIG,
        model_params_defaults: Mapping[str, str] | None = None,
        model_params_overrides: Mapping[str, Mapping[str, Mapping[str, object]]] | None = None,
    ) -> None:
        """Load model configuration and environment defaults without clients.

        Args:
            config_path: TOML file containing configured model profiles, or
                None for Python profiles / explicit specs only.
            profiles: Python model profiles; requires config_path=None.
            aws_config_path: Connection file retained for lazy AWS loading; None
                for runs without AWS models (Bedrock/SageMaker then raise
                ProviderConfigurationError).
            model_params_defaults: Configured model IDs overriding profile defaults.
            model_params_overrides: Per-profile, per-model override tables (parameters to
                replace, plus an optional `unset` list) applied over the configured
                entries; the layer a benchmark config uses.

        Raises:
            ProviderConfigurationError: Model configuration cannot be loaded,
                contains invalid profiles or entries, has two sources, or an
                override names an unconfigured profile or model.
        """
        if config_path is not None:
            if profiles is not None:
                raise ProviderConfigurationError(
                    "Pass config_path=None when supplying Python profiles."
                )
            self._config = load_provider_config(config_path)
        else:
            try:
                self._config = ProviderConfig(profiles=profiles or {})
            except ValueError as error:
                raise ProviderConfigurationError(str(error)) from error
        self._aws_config_path = None if aws_config_path is None else Path(aws_config_path)
        if model_params_defaults:
            profiles = dict(self._config.profiles)
            for profile, model_id in model_params_defaults.items():
                if not isinstance(model_id, str) or not model_id.strip():
                    raise ProviderConfigurationError("Profile model defaults must be nonempty model IDs.")
                spec = self._config.resolve(ModelSelection(profile, model_id))
                profiles[profile] = replace(profiles[profile], default_model=spec.model_id)
            self._config = replace(self._config, profiles=profiles)
        if model_params_overrides:
            profiles = dict(self._config.profiles)
            for profile_name, overrides in model_params_overrides.items():
                if profile_name not in profiles:
                    raise ProviderConfigurationError(f"Unknown model profile {profile_name!r}.")
                models = dict(profiles[profile_name].models)
                for model_id, override in overrides.items():
                    if model_id not in models:
                        raise ProviderConfigurationError(
                            f"Profile {profile_name!r} has no configured model {model_id!r}."
                        )
                    models[model_id] = override_model_spec(
                        models[model_id], override, where=f"overrides for {profile_name}.{model_id}",
                    )
                profiles[profile_name] = replace(profiles[profile_name], models=models)
            self._config = replace(self._config, profiles=profiles)
        load_provider_environment()

    def validate(self, selections: Sequence[ModelSelection | ModelSpec]) -> None:
        """Check selections and specs without importing adapters or creating clients."""

        validate_selections(self._config, selections)

    @property
    def profiles(self) -> tuple[str, ...]:
        """Return configured profile names without creating clients."""

        return tuple(self._config.profiles)

    def describe(self, selection: ModelSelection | ModelSpec) -> ModelMetadata:
        """Describe a selection or spec without constructing a model/client."""

        spec = self._config.resolve(selection)
        region = None
        if spec.provider in {"bedrock", "sagemaker"}:
            from provider.aws_service.settings import AWSConfigurationError, load_aws_settings

            try:
                settings = load_aws_settings(self._aws_config_path)
            except AWSConfigurationError as error:
                raise ProviderConfigurationError("Cannot load AWS connection configuration.") from error
            region = (
                settings.effective_region
                if spec.provider == "bedrock"
                else settings.effective_sagemaker_region
            )
        return ModelMetadata(
            profile=selection.profile if isinstance(selection, ModelSelection) else None,
            model_id=spec.model_id,
            provider=spec.provider,
            parameters=spec.parameters,
            region=region,
        )

    @contextmanager
    def open(self) -> Generator["ProviderSession", None, None]:
        """Own models/transports until all caller invocations and streams finish."""

        session = ProviderSession(self._config, self._aws_config_path)
        try:
            yield session
        finally:
            session.close()


class ProviderSession:
    """Resolve scoped models and own compatible provider clients across scopes."""

    def __init__(self, config: ProviderConfig, aws_config_path: Path | None) -> None:
        """Create empty caches and resource ownership for a config snapshot."""

        self._config = config
        self._aws_config_path = aws_config_path
        self._stack = ExitStack()
        self._lock = Lock()
        self._closed = False
        self._handles: dict[tuple[str, str | None, str, str], ModelHandle] = {}
        self._aws_settings: AWSSettings | None = None
        self._aws_session: Any = None
        self._aws_clients: dict[str, Any] = {}
        self._codex_pools: dict[tuple[str, str | None], CodexClientPool] = {}
        self._openrouter_clients: dict[tuple[SecretStr, str | None], tuple[OpenRouter, AbstractEventLoop]] = {}

    def resolve(self, selection: ModelSelection | ModelSpec, *, scope: str) -> ModelHandle:
        """Resolve a configured selection or explicit spec for one scope.

        A spec has no profile. Reusing a scope/profile/provider/model identity
        with different parameters is rejected; use another scope instead.
        """

        with self._lock:
            if self._closed:
                raise ProviderUnavailableError("Provider session is closed.")
            if not isinstance(scope, str) or not scope.strip():
                raise ProviderConfigurationError("scope must be a nonempty string.")
            spec = self._config.resolve(selection)
            profile = selection.profile if isinstance(selection, ModelSelection) else None
            key = (scope, profile, spec.provider, spec.model_id)
            handle = self._handles.get(key)
            if handle is None:
                handle = self._handles[key] = self._build(profile, spec)
            elif handle.metadata.parameters != spec.parameters:
                raise ProviderConfigurationError(
                    "Scope already has this model with different parameters; use another scope.",
                    provider=spec.provider,
                    model_id=spec.model_id,
                )
            return handle

    @property
    def usage(self) -> UsageTotals | None:
        """Return usage summed over every handle in this open session.

        The result is null until some handle's first model call finishes.
        """

        with self._lock:
            if self._closed:
                raise ProviderUnavailableError("Provider session is closed.")
            handles = list(self._handles.values())
        usages = [usage for handle in handles if (usage := handle.usage) is not None]
        if not usages:
            return None
        return UsageTotals(
            input_tokens=sum(usage["input_tokens"] for usage in usages),
            output_tokens=sum(usage["output_tokens"] for usage in usages),
            cache_read_tokens=sum(usage["cache_read_tokens"] for usage in usages),
            cache_write_tokens=sum(usage["cache_write_tokens"] for usage in usages),
            model_latency_ms=sum(usage["model_latency_ms"] for usage in usages),
            call_latency_ms=sum(usage["call_latency_ms"] for usage in usages),
        )

    def close(self) -> None:
        """Close each owned resource once, including after partial initialization."""

        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._stack.close()
            finally:
                self._handles.clear()
                self._codex_pools.clear()
                self._openrouter_clients.clear()
                self._aws_clients.clear()
                self._aws_session = None

    def _build(self, profile: str | None, spec: ModelSpec) -> ModelHandle:
        """Construct an uncached model handle and register owned resources.

        Called under the session lock. Import only the selected adapter and
        attach immutable metadata and reuse the session's compatible clients.

        Raises:
            ProviderConfigurationError: Configured model parameters are invalid.
            ProviderUnavailableError: A selected dependency, credential, or
                transport is unavailable.
        """
        try:
            module = importlib.import_module(
                f"provider.{spec.provider}_provider.model"
                if spec.provider in _OPTIONAL_DEPENDENCIES
                else f"provider.aws_service.{spec.provider}"
            )
        except ModuleNotFoundError as error:
            if error.name not in _OPTIONAL_DEPENDENCIES.get(spec.provider, ()):
                raise
            raise ProviderUnavailableError(
                f"Install the {spec.provider} provider from the repository root "
                f"with python -m pip install --group {spec.provider}.",
                provider=spec.provider,
                model_id=spec.model_id,
                diagnostics={"exception_type": type(error).__name__},
            ) from error

        parameters = {
            name: thaw_json_value(value) for name, value in spec.parameters.items()
        }
        region = None
        try:
            if spec.provider in {"bedrock", "sagemaker"}:
                if self._aws_session is None:
                    self._aws_session = module.boto3.Session()
                if self._aws_session.get_credentials() is None:
                    raise ProviderConfigurationError(
                        "AWS credentials are not configured."
                    )
                client = self._aws_client(spec.provider, module)
                region = client.meta.region_name
                if spec.provider == "bedrock":
                    model = module.create_bedrock_model(
                        model_id=spec.model_id,
                        client=client,
                        model_kwargs=parameters,
                    )
                else:
                    model = module.create_sagemaker_chat_model(
                        endpoint_name=spec.model_id,
                        client=client,
                        model_kwargs=parameters,
                    )
            elif spec.provider == "openrouter":
                api_key = SecretStr(load_openrouter_api_key())
                connection = (api_key, os.getenv("OPENROUTER_API_BASE"))
                shared = self._openrouter_clients.get(connection)
                try:
                    model = module.create_openrouter_model(
                        spec.model_id,
                        parameters.get("reasoning_effort"),
                        api_key=api_key.get_secret_value(),
                        client=shared[0] if shared is not None else None,
                    )
                    if shared is None:
                        loop = self._stack.enter_context(module.open_openrouter_client(model.client))
                        shared = self._openrouter_clients[connection] = (model.client, loop)
                    model._session_loop = shared[1]
                except (TransportError, OSError) as error:
                    raise ProviderUnavailableError(
                        "Cannot initialize OpenRouter client.",
                        provider=spec.provider,
                        model_id=spec.model_id,
                        diagnostics={"exception_type": type(error).__name__},
                    ) from error
            else:
                model = module.CodexAppServerChatModel(
                    model=spec.model_id, **parameters,
                )
                key = (spec.model_id, model.reasoning_effort)
                if key not in self._codex_pools:
                    pool = self._codex_pools[key] = module.CodexClientPool()
                    self._stack.callback(pool.close)
                model._pool = self._codex_pools[key]
                self._stack.callback(model.close)
        except ValidationError as error:
            raise ProviderConfigurationError(
                "Configured model parameters are invalid.",
                provider=spec.provider,
                model_id=spec.model_id,
            ) from error
        except ProviderError as error:
            if error.provider is None:
                error.provider = spec.provider
            if error.model_id is None:
                error.model_id = spec.model_id
            raise

        return ModelHandle(
            model=model,
            metadata=ModelMetadata(
                profile=profile,
                model_id=spec.model_id,
                provider=spec.provider,
                parameters=spec.parameters,
                region=region,
            ),
        )

    def _aws_client(self, provider: str, module: Any) -> Any:
        """Return the session's lazy runtime client for the selected AWS adapter.

        Called under the session lock. Load connection settings once and
        register each created runtime transport for exactly-once cleanup.

        Raises:
            ProviderConfigurationError: AWS settings cannot be loaded.
            ProviderUnavailableError: An AWS session or client cannot start.
        """
        from botocore.exceptions import BotoCoreError, ClientError

        from provider.aws_service.settings import (
            AWSConfigurationError,
            load_aws_settings,
        )

        try:
            if self._aws_settings is None:
                self._aws_settings = load_aws_settings(self._aws_config_path)
            if provider not in self._aws_clients:
                create = (
                    module.create_bedrock_client
                    if provider == "bedrock"
                    else module.create_sagemaker_client
                )
                client = create(self._aws_settings, session=self._aws_session)
                self._stack.callback(client.close)
                self._aws_clients[provider] = client
        except AWSConfigurationError as error:
            raise ProviderConfigurationError(
                "Cannot load AWS connection configuration.", provider=provider,
            ) from error
        except (BotoCoreError, ClientError, OSError) as error:
            raise ProviderUnavailableError(
                "Cannot initialize AWS runtime client.",
                provider=provider,
                diagnostics={"exception_type": type(error).__name__},
            ) from error
        return self._aws_clients[provider]
