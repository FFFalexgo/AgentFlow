"""Load typed provider and per-agent model settings."""

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

ModelProvider = Literal["aws", "codex", "openrouter", "openrouter-haiku"]
SUPPORTED_MODEL_PROVIDERS = frozenset({"aws", "codex", "openrouter", "openrouter-haiku"})
REASONING_EFFORTS = {
    "codex": frozenset(
        {"none", "low", "medium", "high", "xhigh", "max"}
    ),
    "openrouter": frozenset(
        {"none", "minimal", "low", "medium", "high", "xhigh", "max"}
    ),
    "openrouter-haiku": frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"}),
}
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AGENT_CONFIG = PROJECT_ROOT / "config" / "agents.toml"


class AgentConfigurationError(ValueError):
    """Raised when agent model configuration is invalid."""


@dataclass(frozen=True)
class AgentModelSettings:
    """Provider-specific model identifiers and reasoning for one agent."""

    models: dict[ModelProvider, str]
    reasoning: dict[ModelProvider, str]

    def model_for(self, provider: ModelProvider) -> str | None:
        """Return this agent's configured model for one provider."""

        return self.models.get(provider)

    def reasoning_for(self, provider: ModelProvider) -> str | None:
        """Return this agent's configured reasoning for one provider."""

        return self.reasoning.get(provider)


@dataclass(frozen=True)
class ModelConfiguration:
    """Global provider selection and per-agent model settings."""

    provider: ModelProvider
    agents: dict[str, AgentModelSettings]


def load_agent_model_settings(
    config_path: Path = DEFAULT_AGENT_CONFIG,
) -> ModelConfiguration:
    """Load the global provider and models keyed by agent name."""

    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
        provider = document["provider"]
        if provider not in SUPPORTED_MODEL_PROVIDERS:
            raise ValueError(
                "provider must be one of "
                f"{sorted(SUPPORTED_MODEL_PROVIDERS)}"
            )
        agents = document["agents"]
        if not isinstance(agents, dict):
            raise TypeError("agents must be a table")
        resolved_provider = cast(ModelProvider, provider)
        settings = {
            name: _agent_settings(name, values)
            for name, values in agents.items()
        }
        for name, agent_settings in settings.items():
            if agent_settings.model_for(resolved_provider) is None:
                raise ValueError(
                    f"agents.{name}.models.{resolved_provider} is required "
                    f"when provider is {resolved_provider!r}"
                )
            if (
                resolved_provider == "codex"
                and agent_settings.reasoning_for("codex") is None
            ):
                raise ValueError(
                    f"agents.{name}.reasoning.codex is required when "
                    "provider is 'codex'"
                )
        return ModelConfiguration(
            provider=resolved_provider,
            agents=settings,
        )
    except (
        KeyError,
        OSError,
        TypeError,
        UnicodeError,
        ValueError,
        tomllib.TOMLDecodeError,
    ) as error:
        raise AgentConfigurationError(
            f"Cannot load agent model configuration {config_path}: {error}"
        ) from error


def _agent_settings(name: str, values: object) -> AgentModelSettings:
    if not isinstance(values, dict):
        raise TypeError(f"agents.{name} must be a table")
    if "provider" in values:
        raise ValueError(
            f"agents.{name}.provider is not supported; set top-level "
            "provider instead"
        )
    raw_models = values.get("models")
    if not isinstance(raw_models, dict):
        raise TypeError(f"agents.{name}.models must be a table")

    models: dict[ModelProvider, str] = {}
    for model_provider, model_id in raw_models.items():
        if model_provider not in SUPPORTED_MODEL_PROVIDERS:
            raise ValueError(
                f"agents.{name}.models contains unsupported provider "
                f"{model_provider!r}"
            )
        if not isinstance(model_id, str) or not model_id.strip():
            raise ValueError(
                f"agents.{name}.models.{model_provider} must be a "
                "non-empty string"
            )
        models[cast(ModelProvider, model_provider)] = model_id.strip()

    raw_reasoning = values.get("reasoning", {})
    if not isinstance(raw_reasoning, dict):
        raise TypeError(f"agents.{name}.reasoning must be a table")
    reasoning: dict[ModelProvider, str] = {}
    for reasoning_provider, effort in raw_reasoning.items():
        supported_efforts = REASONING_EFFORTS.get(reasoning_provider)
        if supported_efforts is None:
            raise ValueError(
                f"agents.{name}.reasoning contains unsupported provider "
                f"{reasoning_provider!r}"
            )
        if (
            not isinstance(effort, str)
            or effort not in supported_efforts
        ):
            raise ValueError(
                f"agents.{name}.reasoning.{reasoning_provider} must be one "
                f"of {sorted(supported_efforts)}"
            )
        reasoning[cast(ModelProvider, reasoning_provider)] = effort
    return AgentModelSettings(models=models, reasoning=reasoning)
