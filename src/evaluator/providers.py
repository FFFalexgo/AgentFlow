"""Select and manage role models using the existing provider packages.

Codex and OpenRouter model behavior stays in their provider packages. AWS settings and boto3 client construction stay in aws; this module connects that client to LangChain's ChatBedrockConverse. Only selection, role defaults, and client lifetime belong here.
"""

import tomllib
from collections.abc import Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import JsonValue

DEFAULT_MODEL_CONFIG = Path(__file__).resolve().parents[2] / "config/agents.toml"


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
            provider: "codex", "aws", or "openrouter"; None uses the provider in config/agents.toml.
            roles: Distinct model roles needed by the caller; these names have no benchmark-specific behavior.
            model_ids: Optional per-role model overrides. Other roles use the configured executor model for this provider.
            reasoning_effort: Codex/OpenRouter reasoning override; otherwise use that provider's executor reasoning. Codex defaults to low; OpenRouter leaves reasoning unspecified when omitted.
            config_path: Agent/model TOML configuration to read. AWS connection settings use the existing aws package.

        Raises:
            ValueError: The provider, roles, or model IDs are invalid.
            OSError: The model configuration cannot be read.
        """
        settings = tomllib.loads(Path(config_path).read_text(encoding="utf-8"))
        self.provider = settings.get("provider") if provider is None else provider
        if self.provider not in {"codex", "aws", "openrouter"}:
            raise ValueError("Select codex, aws, or openrouter as the model provider.")
        roles = tuple(roles)
        if not roles or len(set(roles)) != len(roles) or any(not role.strip() for role in roles):
            raise ValueError("Model roles must be distinct nonempty names.")
        overrides = dict(model_ids or {})
        if overrides.keys() - set(roles):
            raise ValueError("Model overrides must refer to requested roles.")
        executor = settings["agents"]["executor"]
        default_model = executor.get("models", {}).get(self.provider)
        self.model_ids = {role: overrides.get(role, default_model) for role in roles}
        if any(not isinstance(value, str) or not value.strip() for value in self.model_ids.values()):
            raise ValueError("Configure a nonempty model ID for every requested role.")
        self.model_ids = {role: value.strip() for role, value in self.model_ids.items()}
        self.reasoning_effort = (
            reasoning_effort if reasoning_effort is not None
            else executor.get("reasoning", {}).get(
                self.provider, "low" if self.provider == "codex" else None,
            )
        )
        self.profile_key = "amazon_bedrock" if self.provider == "aws" else self.provider
        self._aws_settings = None
        if self.provider == "aws":
            from aws import load_aws_settings

            self._aws_settings = load_aws_settings()

    @property
    def provenance(self) -> dict[str, JsonValue]:
        """Return resolved provider/model settings suitable for saved results, excluding credentials."""
        return {
            "provider": self.provider, "profile_key": self.profile_key,
            "models": dict(self.model_ids),
            "reasoning_effort": self.reasoning_effort if self.provider != "aws" else None,
            "region": self._aws_settings.effective_region if self._aws_settings else None,
        }

    @contextmanager
    def open(self) -> Iterator[dict[str, BaseChatModel]]:
        """Create this scope's role models and close all owned clients on exit.

        Codex and OpenRouter own separate clients per model; AWS models share one Bedrock client within the scope. OpenRouter uses its SDK's synchronous context manager for this synchronous scope. Model state is never shared between scopes. Provider errors propagate after closing any clients already created.

        Yields:
            LangChain models keyed by the configured role names, valid until the scope exits. Callers must finish model consumers before exiting and leave client cleanup to this scope.
        """
        with ExitStack() as stack:
            if self.provider == "codex":
                from codex_provider import CodexAppServerChatModel

                models = {}
                for role, model_id in self.model_ids.items():
                    model = CodexAppServerChatModel(
                        model=model_id, reasoning_effort=self.reasoning_effort,
                    )
                    stack.callback(model.close)
                    models[role] = model
            elif self.provider == "openrouter":
                from openrouter_provider import create_openrouter_model

                models = {}
                for role, model_id in self.model_ids.items():
                    model = create_openrouter_model(model_id, self.reasoning_effort)
                    stack.enter_context(model.client)
                    models[role] = model
            else:
                from aws import create_bedrock_client
                from langchain_aws import ChatBedrockConverse

                client = create_bedrock_client(self._aws_settings)
                stack.callback(client.close)
                models = {
                    role: ChatBedrockConverse(
                        model=model_id, client=client, bedrock_client=client,
                    )
                    for role, model_id in self.model_ids.items()
                }
            yield models
