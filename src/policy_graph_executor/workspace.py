"""Execution workspace aggregate and lifecycle."""

import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime
from importlib.resources import files
from pathlib import Path

from policy_graph_executor.graph import PolicyGraph
from policy_graph_executor.history import HistorySession
from policy_graph_executor.validation import (
    DEFAULT_GRAPH_SCHEMA,
    DEFAULT_HISTORY_SCHEMA,
    DEFAULT_OVERLAY_SCHEMA,
)

SAFE_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class WorkspaceError(ValueError):
    """Raised when a workspace cannot be initialized or loaded."""


@dataclass(frozen=True, slots=True)
class WorkspaceConfig:
    """Inputs required to initialize one execution workspace."""

    runtime_root: Path
    graph: PolicyGraph
    memory_source_path: Path
    execution_id: str
    inputs_source_directory: Path | None = None
    history_schema_path: Path = DEFAULT_HISTORY_SCHEMA
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class WorkspacePaths:
    """Resolved paths owned by one execution."""

    root: Path
    graph: Path
    overlay: Path | None
    agents: Path
    memory: Path
    node_history: Path
    inputs: Path


@dataclass(slots=True)
class ExecutionWorkspace:
    """Aggregate root for one graph execution workspace."""

    execution_id: str
    paths: WorkspacePaths
    graph: PolicyGraph
    history: HistorySession

    @classmethod
    def initialize(cls, config: WorkspaceConfig) -> "ExecutionWorkspace":
        """Create and return one new execution workspace."""

        _validate_execution_id(config.execution_id)
        policy_root = config.runtime_root.resolve() / config.graph.policy_id
        workspace_root = policy_root / config.execution_id
        if workspace_root.exists():
            raise WorkspaceError(
                f"Execution workspace already exists: {workspace_root}"
            )
        policy_root.mkdir(parents=True, exist_ok=True)
        temporary_root = Path(
            tempfile.mkdtemp(prefix=f".{config.execution_id}.", dir=policy_root)
        )
        temporary_paths = _workspace_paths(
            temporary_root,
            include_overlay=config.graph.has_overlay,
        )
        try:
            temporary_paths.inputs.mkdir()
            shutil.copy2(config.graph.graph_path, temporary_paths.graph)
            if temporary_paths.overlay is not None:
                shutil.copy2(config.graph.overlay_path, temporary_paths.overlay)
            temporary_paths.agents.write_text(
                files("policy_graph_executor.agent")
                .joinpath("AGENTS.md")
                .read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            memory = config.memory_source_path.read_bytes()
            placeholder = b"<execution_id>"
            if memory.count(placeholder) != 1:
                raise WorkspaceError(
                    "memory.md must contain one <execution_id> placeholder."
                )
            temporary_paths.memory.write_bytes(
                memory.replace(
                    placeholder,
                    config.execution_id.encode("utf-8"),
                )
            )
            if config.inputs_source_directory is not None:
                _copy_inputs(
                    config.inputs_source_directory,
                    temporary_paths.inputs,
                )
            history = HistorySession.initialize(
                temporary_paths.node_history,
                execution_id=config.execution_id,
                graph=config.graph,
                schema_path=config.history_schema_path,
                created_at=config.created_at,
            )
            temporary_root.rename(workspace_root)
        except Exception:
            shutil.rmtree(temporary_root, ignore_errors=True)
            raise
        final_paths = _workspace_paths(
            workspace_root,
            include_overlay=config.graph.has_overlay,
        )
        history.path = final_paths.node_history
        return cls(
            execution_id=config.execution_id,
            paths=final_paths,
            graph=config.graph,
            history=history,
        )

    @classmethod
    def load(
        cls,
        root: Path,
        execution_id: str,
        graph_schema_path: Path = DEFAULT_GRAPH_SCHEMA,
        overlay_schema_path: Path = DEFAULT_OVERLAY_SCHEMA,
        history_schema_path: Path = DEFAULT_HISTORY_SCHEMA,
    ) -> "ExecutionWorkspace":
        """Load one existing execution workspace and its live history."""

        _validate_execution_id(execution_id)
        workspace_root = root.resolve()
        if workspace_root.name != execution_id:
            raise WorkspaceError(
                f"Workspace directory {workspace_root.name!r} does not match "
                f"execution ID {execution_id!r}."
            )
        paths = _workspace_paths(
            workspace_root,
            include_overlay=(workspace_root / "overlay.json").exists(),
        )
        _require_workspace_paths(paths)
        graph = PolicyGraph.load(
            paths.graph,
            overlay_path=paths.overlay,
            graph_schema_path=graph_schema_path,
            overlay_schema_path=overlay_schema_path,
        )
        if workspace_root.parent.name != graph.policy_id:
            raise WorkspaceError(
                f"Workspace policy directory {workspace_root.parent.name!r} "
                f"does not match graph policy ID {graph.policy_id!r}."
            )
        history = HistorySession.load(
            paths.node_history,
            execution_id=execution_id,
            graph=graph,
            schema_path=history_schema_path,
        )
        return cls(
            execution_id=execution_id,
            paths=paths,
            graph=graph,
            history=history,
        )


def _workspace_paths(root: Path, include_overlay: bool) -> WorkspacePaths:
    return WorkspacePaths(
        root=root,
        graph=root / "graph.json",
        overlay=root / "overlay.json" if include_overlay else None,
        agents=root / "AGENTS.md",
        memory=root / "memory.md",
        node_history=root / "node-history.json",
        inputs=root / "inputs",
    )


def _require_workspace_paths(paths: WorkspacePaths) -> None:
    required = [
        paths.graph,
        paths.agents,
        paths.memory,
        paths.node_history,
        paths.inputs,
    ]
    if paths.overlay is not None:
        required.append(paths.overlay)
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        raise WorkspaceError(f"Workspace paths are missing: {', '.join(missing)}")


def _validate_execution_id(execution_id: str) -> None:
    if (
        not SAFE_PATH_SEGMENT.fullmatch(execution_id)
        or execution_id in {".", ".."}
    ):
        raise WorkspaceError(
            "execution_id must be one safe path segment containing letters, "
            "numbers, dots, underscores, or hyphens."
        )


def _copy_inputs(source: Path, target: Path) -> None:
    if not source.is_dir():
        raise WorkspaceError(
            f"inputs_source_directory must be a directory: {source}"
        )
    symlinks = [path for path in source.rglob("*") if path.is_symlink()]
    if symlinks:
        raise WorkspaceError(
            f"Input directories must not contain symbolic links: {symlinks[0]}"
        )
    for child in source.iterdir():
        destination = target / child.name
        if child.is_dir():
            shutil.copytree(child, destination)
        elif child.is_file():
            shutil.copy2(child, destination)
        else:
            raise WorkspaceError(f"Unsupported input path: {child}")
