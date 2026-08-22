from pathlib import Path

import pytest

from executor.settings import (
    AgentConfigurationError,
    AgentModelSettings,
    ModelConfiguration,
    load_agent_model_settings,
)


def test_checked_in_configuration_selects_codex_globally() -> None:
    settings = load_agent_model_settings()

    executor_models = {
        "codex": "gpt-5.6-luna",
        "aws": "global.anthropic.claude-sonnet-5",
        "openrouter": "deepseek/deepseek-v4-flash",
        "openrouter-haiku": "anthropic/claude-haiku-4.5",
    }
    hook_models = {
        "codex": "gpt-5.6-sol",
        "aws": "global.anthropic.claude-sonnet-5",
        "openrouter": "anthropic/claude-sonnet-5",
        "openrouter-haiku": "anthropic/claude-haiku-4.5",
    }
    assert settings == ModelConfiguration(
        provider="codex",
        agents={
            "executor": AgentModelSettings(
                models=executor_models,
                reasoning={
                    "codex": "medium",
                    "openrouter": "high",
                    "openrouter-haiku": "medium",
                },
            ),
            "hook": AgentModelSettings(
                models=hook_models,
                reasoning={
                    "codex": "medium",
                    "openrouter": "high",
                    "openrouter-haiku": "medium",
                },
            ),
        },
    )
    assert settings.agents["executor"].model_for("codex") == (
        "gpt-5.6-luna"
    )
    assert settings.agents["executor"].reasoning_for("codex") == "medium"


def test_loads_global_provider_and_per_agent_models(tmp_path: Path) -> None:
    config = tmp_path / "agents.toml"
    config.write_text(
        """
provider = "aws"

[agents.executor.models]
codex = "gpt-test"
aws = "bedrock-test"
""".lstrip(),
        encoding="utf-8",
    )

    settings = load_agent_model_settings(config)

    assert settings.provider == "aws"
    assert settings.agents["executor"].model_for("codex") == "gpt-test"
    assert settings.agents["executor"].model_for("aws") == "bedrock-test"
    assert settings.agents["executor"].reasoning_for("aws") is None


@pytest.mark.parametrize(
    "document, message",
    [
        ("[models]\n", "Cannot load"),
        (
            "provider = 'unknown'\n[agents.executor.models]\n"
            "codex = 'gpt-test'\n",
            "provider must be one of",
        ),
        (
            "provider = 'aws'\n[agents.executor.models]\n"
            "codex = 'gpt-test'\n",
            "models.aws is required",
        ),
        (
            "provider = 'codex'\n[agents.executor]\n"
            "provider = 'codex'\n[agents.executor.models]\n"
            "codex = 'gpt-test'\n",
            "set top-level provider",
        ),
        (
            "provider = 'codex'\n[agents.executor.models]\n"
            "codex = ''\n",
            "must be a non-empty string",
        ),
        (
            "provider = 'codex'\n[agents.executor.models]\n"
            "codex = 'gpt-test'\n",
            "reasoning.codex is required",
        ),
        (
            "provider = 'codex'\n[agents.executor.models]\n"
            "codex = 'gpt-test'\n[agents.executor.reasoning]\n"
            "codex = 'extreme'\n",
            "reasoning.codex must be one of",
        ),
        (
            "provider = 'aws'\n[agents.executor.models]\n"
            "aws = 'bedrock-test'\n[agents.executor.reasoning]\n"
            "aws = 'high'\n",
            "reasoning contains unsupported provider",
        ),
    ],
)
def test_rejects_invalid_agent_configuration(
    tmp_path: Path,
    document: str,
    message: str,
) -> None:
    config = tmp_path / "agents.toml"
    config.write_text(document, encoding="utf-8")

    with pytest.raises(AgentConfigurationError, match=message):
        load_agent_model_settings(config)
