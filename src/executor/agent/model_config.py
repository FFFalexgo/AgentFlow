"""Load editable agent model profiles from TOML."""

import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_AGENT_MODEL_CONFIG = PROJECT_ROOT / "config" / "agents.toml"


def load_agent_model_profiles(
    config_path: Path = DEFAULT_AGENT_MODEL_CONFIG,
) -> dict[str, dict[str, str]]:
    """Load validated agent model and harness-profile keys."""

    try:
        config = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise ValueError(
            f"Cannot load agent model configuration {config_path}: {error}"
        ) from error
    agents = config.get("agents")
    if not isinstance(agents, dict) or not agents:
        raise ValueError(
            "Agent model configuration must contain a non-empty "
            "[agents] table."
        )

    profiles: dict[str, dict[str, str]] = {}
    for agent_name, values in agents.items():
        if not isinstance(values, dict):
            raise ValueError(
                f"Agent profile {agent_name!r} must be a TOML table."
            )
        unknown = set(values) - {"model", "profile_key"}
        if unknown:
            raise ValueError(
                f"Agent profile {agent_name!r} has unknown fields: "
                f"{', '.join(sorted(unknown))}"
            )
        model = values.get("model")
        if not isinstance(model, str) or not model.strip():
            raise ValueError(
                f"Agent profile {agent_name!r} requires a non-empty model."
            )
        profile_key = values.get("profile_key", model)
        if not isinstance(profile_key, str) or not profile_key.strip():
            raise ValueError(
                f"Agent profile {agent_name!r} requires a non-empty "
                "profile_key when supplied."
            )
        profiles[agent_name] = {
            "model": model.strip(),
            "profile_key": profile_key.strip(),
        }
    return profiles
