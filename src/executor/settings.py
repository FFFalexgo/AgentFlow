"""Load executor-specific configuration values from TOML files."""

import tomllib
from dataclasses import dataclass
from pathlib import Path

from executor.types import ExecutorType, MemoryFormat

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AGENT_CONFIG = PROJECT_ROOT / "config" / "agents.toml"
DEFAULT_WORKSPACE_STORE_ROOT = PROJECT_ROOT / "runtime"
DEFAULT_SKILLS_PATH = "/skills"
NODE_RECURSION_LIMIT = 50

# Tools deepagents' harness profile excludes for every node and hook agent.
EXCLUDED_HARNESS_TOOLS = frozenset({
    "execute", 
    "ls", 
    "glob", 
    "grep", 
    "write_file", 
    "edit_file", 
    "read_file",
})

DEFAULT_EXECUTOR_TYPE: ExecutorType = "deepagent"
DEFAULT_MEMORY_FORMAT: MemoryFormat = "json"


class ExecutorConfigurationError(ValueError):
    """Raised when executor configuration cannot be loaded."""


@dataclass(frozen=True)
class TrackingSettings:
    """Controls which optional fields are recorded in node history entries."""

    usage: bool = True
    trajectory: bool = True


def load_tracking_settings(
    config_path: Path = DEFAULT_AGENT_CONFIG,
) -> TrackingSettings:
    """Load executor tracking switches from agents TOML.

    Purpose:
        Read optional [tracking] flags that control usage and trajectory
        persistence in executor history entries.

    Inputs:
        config_path: Path to a TOML document containing an optional
            [tracking] table.

    Outputs:
        TrackingSettings with boolean usage and trajectory flags.

    Typical response example:
        TrackingSettings(usage=True, trajectory=True)
    """

    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise ExecutorConfigurationError(
            f"Cannot load tracking configuration {config_path}: {error}"
        ) from error

    tracking = document.get("tracking", {})
    return TrackingSettings(
        usage=tracking.get("usage", True),
        trajectory=tracking.get("trajectory", True),
    )