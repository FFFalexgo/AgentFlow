from pathlib import Path

import pytest

from executor.agent.model_config import (
    DEFAULT_AGENT_MODEL_CONFIG,
    load_agent_model_profiles,
)


def test_default_agent_model_configuration_loads() -> None:
    profiles = load_agent_model_profiles()
    assert profiles["executor"]["model"]
    assert profiles["executor"]["profile_key"]
    assert DEFAULT_AGENT_MODEL_CONFIG.name == "agents.toml"


def test_agent_model_configuration_supports_multiple_agents(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agents.toml"
    config_path.write_text(
        """
[agents.executor]
model = "provider:executor-model"

[agents.reviewer]
model = "provider:review-model"
profile_key = "provider"
""".lstrip(),
        encoding="utf-8",
    )
    assert load_agent_model_profiles(config_path) == {
        "executor": {
            "model": "provider:executor-model",
            "profile_key": "provider:executor-model",
        },
        "reviewer": {
            "model": "provider:review-model",
            "profile_key": "provider",
        },
    }


def test_agent_model_configuration_rejects_invalid_profiles(
    tmp_path: Path,
) -> None:
    config_path = tmp_path / "agents.toml"
    config_path.write_text(
        "[agents.executor]\nmodel = \"\"\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="non-empty model"):
        load_agent_model_profiles(config_path)
