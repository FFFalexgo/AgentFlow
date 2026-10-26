"""Select and manage role models using the existing provider packages.

Codex and OpenRouter model behavior stays in their provider packages. AWS settings and boto3 client construction stay in aws; this module connects those clients to LangChain's ChatBedrockConverse or ChatSagemakerOpenAI. Only selection, role defaults, and client lifetime belong here.
"""

import tomllib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import JsonValue, TypeAdapter

DEFAULT_MODEL_CONFIG = Path(__file__).resolve().parents[2] / "config/agents.toml"


def _agent_params(table: Mapping[str, Any], name: str) -> dict[str, Any]:
    """Return one `[agents.<name>.params]` table, validated as a table.

    May be a flat params table or per-model-family sub-tables; callers resolve
    the family with `provider.aws_service.select_model_params`.
    """

    params = table.get("params", {})
    if not isinstance(params, dict):
        raise ValueError(f"Configure agents.{name}.params as a table of inference settings.")
    return dict(params)


class ModelProvider:
    """Resolve model settings once and open independent clients for each execution scope.

    Configuration belongs to this service; each open() scope owns its clients and closes them on exit, including partial initialization failures. Scopes may run in separate worker threads. Constructing the service reads configuration but does not create clients or invoke models.
    """

    def __init__(
        self, provider: str | None = None, *,
        roles: Sequence[str] = ("agent", "simulator", "judge"),
        model_ids: Mapping[str, str] | None = None,
        reasoning_effort: str | None = None,
        config_path: str | Path = DEFAULT_MODEL_CONFIG,
    ) -> None:
        """Resolve a provider and role models using existing project configuration.

        Args:
            provider: "codex", "aws", "sagemaker", or "openrouter"; None uses the configured provider. "aws" is Bedrock; "sagemaker" invokes a deployed endpoint.
            roles: Distinct model roles needed by the caller; these names have no benchmark-specific behavior.
            model_ids: Optional per-role model overrides. Other roles use the configured executor model for this provider, which is the endpoint name for "sagemaker".
            reasoning_effort: Codex/OpenRouter reasoning override; otherwise use that provider's executor reasoning. Codex defaults to low; OpenRouter leaves reasoning unspecified when omitted.
            config_path: Agent/model TOML path. OpenRouter routing is selected by model ID from openrouter.<model>.provider. Bedrock and SageMaker roles also apply agents.executor.params inference settings. AWS connection settings use the existing aws package.

        Raises:
            ValueError: The provider, roles, or model IDs are invalid.
            OSError: The model configuration cannot be read.
        """
        settings = tomllib.loads(Path(config_path).read_text(encoding="utf-8"))
        self.provider = settings.get("provider") if provider is None else provider
        if self.provider not in {"codex", "aws", "sagemaker", "openrouter"}:
            raise ValueError("Select codex, aws, sagemaker, or openrouter as the model provider.")
        roles = tuple(roles)
        if not roles or len(set(roles)) != len(roles) or any(not role.strip() for role in roles):
            raise ValueError("Model roles must be distinct nonempty names.")
        overrides = dict(model_ids or {})
        if overrides.keys() - set(roles):
            raise ValueError("Model overrides must refer to requested roles.")
        agent_settings = settings.get("agents", {})
        if isinstance(agent_settings, list):
            # A benchmark file uses agents for architecture selection, not model defaults.
            agent_settings = {}
        executor = agent_settings.get("executor", {})
        default_model = executor.get("models", {}).get(self.provider)
        if default_model is None and self.provider == "sagemaker":
            # agents.toml identifies a SageMaker deployment with endpoint_name rather than a model ID.
            default_model = executor.get("endpoint_name")
        self.model_ids = {role: overrides.get(role, default_model) for role in roles}
        if any(not isinstance(value, str) or not value.strip() for value in self.model_ids.values()):
            raise ValueError("Configure a nonempty model ID for every requested role.")
        self.model_ids = {role: value.strip() for role, value in self.model_ids.items()}
        self.openrouter_provider: dict[str, dict[str, JsonValue]] = {}
        if self.provider == "openrouter":
            from provider.openrouter_provider.model import resolve_provider_routing

            model_settings = TypeAdapter(dict[str, dict[str, dict[str, JsonValue]]]).validate_python(
                settings.get("openrouter", {}),
            )
            for role, model_id in self.model_ids.items():
                routing = resolve_provider_routing(
                    model_id, model_settings.get(model_id, {}).get("provider"),
                )
                if routing is not None:
                    self.openrouter_provider[role] = routing
        self.reasoning_effort = (
            reasoning_effort if reasoning_effort is not None
            else executor.get("reasoning", {}).get(
                self.provider, "low" if self.provider == "codex" else None,
            )
        )
        if self.provider == "aws":
            self.profile_key: str | None = "amazon_bedrock"
        elif self.provider == "sagemaker":
            # SageMaker chat models have no fixed provider name; the agent derives the harness profile key from the model.
            self.profile_key = None
        else:
            self.profile_key = self.provider
        self._aws_settings = None
        self.model_params: dict[str, Any] = {}
        # None means "no distinct hook config": open() then reuses the agent model for hook.
        self.hook_model_params: dict[str, Any] | None = None
        if self.provider in {"aws", "sagemaker"}:
            from provider.aws_service import load_aws_settings, select_model_params

            self._aws_settings = load_aws_settings()
            # Hook always reuses the agent's resolved model identity (see open()), so its
            # params family is selected against that same identity, not agents.hook.model_id.
            agent_model_id = self.model_ids.get("agent", default_model)
            self.model_params = select_model_params(_agent_params(executor, "executor"), agent_model_id)
            hook_params = select_model_params(_agent_params(agent_settings.get("hook", {}), "hook"), agent_model_id)
            if hook_params:
                self.hook_model_params = hook_params

    @property
    def provenance(self) -> dict[str, JsonValue]:
        """Return resolved provider/model settings suitable for saved results, excluding credentials."""
        provider_limits: dict[str, JsonValue] = {}
        if self.provider == "openrouter":
            from provider.openrouter_provider.model import (
                PROVIDER_MAX_RETRIES,
                REQUEST_TIMEOUT_SECONDS,
            )

            provider_limits = {
                "request_timeout_seconds": REQUEST_TIMEOUT_SECONDS,
                "provider_max_retries": PROVIDER_MAX_RETRIES,
                "provider_retry_scope": "node_when_available_else_request",
                "openrouter_provider": deepcopy(self.openrouter_provider),
            }
        region = None
        if self._aws_settings is not None:
            region = (
                self._aws_settings.effective_sagemaker_region
                if self.provider == "sagemaker"
                else self._aws_settings.effective_region
            )
        return {
            "provider": self.provider, "profile_key": self.profile_key,
            "models": dict(self.model_ids),
            "model_params": dict(self.model_params),
            "reasoning_effort": self.reasoning_effort if self.provider in {"codex", "openrouter"} else None,
            "region": region,
            **provider_limits,
        }

    @contextmanager
    def open(self) -> Iterator[dict[str, BaseChatModel]]:
        """Create this scope's role models and close all owned clients on exit.

        Codex and OpenRouter own separate clients per model; AWS and SageMaker models share one runtime client within the scope. OpenRouter uses its SDK's synchronous context manager for this synchronous scope. Model state is never shared between scopes. Provider errors propagate after closing any clients already created.

        Yields:
            LangChain models keyed by the configured role names, valid until the scope exits. Callers must finish model consumers before exiting and leave client cleanup to this scope.
        """
        with ExitStack() as stack:
            if self.provider == "codex":
                from provider.codex_provider import CodexAppServerChatModel

                models = {}
                for role, model_id in self.model_ids.items():
                    model = CodexAppServerChatModel(
                        model=model_id, reasoning_effort=self.reasoning_effort,
                    )
                    stack.callback(model.close)
                    models[role] = model
            elif self.provider == "openrouter":
                from provider.openrouter_provider import create_openrouter_model

                models = {}
                for role, model_id in self.model_ids.items():
                    model = create_openrouter_model(
                        model_id, self.reasoning_effort,
                        provider=self.openrouter_provider.get(role),
                    )
                    stack.enter_context(model.client)
                    models[role] = model
            elif self.provider in {"sagemaker", "aws"}:
                from provider.aws_service import (
                    create_bedrock_client,
                    create_bedrock_model,
                    create_sagemaker_chat_model,
                    create_sagemaker_client,
                )

                def build(identity: str, params: dict[str, Any]) -> BaseChatModel:
                    if self.provider == "sagemaker":
                        return create_sagemaker_chat_model(
                            endpoint_name=identity, client=client, model_kwargs=dict(params),
                        )
                    return create_bedrock_model(
                        model_id=identity, client=client, model_kwargs=dict(params),
                    )

                client = (
                    create_sagemaker_client(self._aws_settings) if self.provider == "sagemaker"
                    else create_bedrock_client(self._aws_settings)
                )
                stack.callback(client.close)
                models = {role: build(identity, self.model_params) for role, identity in self.model_ids.items()}
                if self.hook_model_params is not None and "agent" in self.model_ids:
                    models["hook"] = build(self.model_ids["agent"], self.hook_model_params)
            yield models
