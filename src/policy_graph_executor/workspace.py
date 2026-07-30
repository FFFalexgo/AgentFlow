"""Execution workspace initialization and validation."""

import json
import re
import shutil
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker

from policy_graph_executor.validation import DEFAULT_GRAPH_SCHEMA, GraphValidationError, canonical_graph_hash, load_and_validate_graph

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_HISTORY_SCHEMA = PROJECT_ROOT / "schema" / "node-history.schema.json"
SAFE_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class WorkspaceError(ValueError):
    """Raised when a workspace cannot be initialized or validated."""


@dataclass(frozen=True, slots=True)
class WorkspaceConfig:
    """Inputs required to initialize one execution workspace."""

    runtime_root: Path
    graph_path: Path
    memory_path: Path
    execution_id: str
    inputs_path: Path | None = None
    graph_schema_path: Path = DEFAULT_GRAPH_SCHEMA
    history_schema_path: Path = DEFAULT_HISTORY_SCHEMA
    created_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class WorkspacePaths:
    """Resolved paths owned by one execution."""

    root: Path
    graph: Path
    agents: Path
    memory: Path
    node_history: Path
    inputs: Path


def initialize_workspace(config: WorkspaceConfig) -> WorkspacePaths:
    """Create, populate, and validate one execution workspace."""

    _validate_execution_id(config.execution_id)
    graph = load_and_validate_graph(config.graph_path, schema_path=config.graph_schema_path)
    policy_id = graph["graph_metadata"]["policy_id"]
    policy_root = config.runtime_root.resolve() / policy_id
    workspace_root = policy_root / config.execution_id
    if workspace_root.exists():
        raise WorkspaceError(f"Execution workspace already exists: {workspace_root}")
    policy_root.mkdir(parents=True, exist_ok=True)
    temporary_root = Path(tempfile.mkdtemp(prefix=f".{config.execution_id}.", dir=policy_root))
    temporary_paths = _workspace_paths(temporary_root)
    try:
        temporary_paths.inputs.mkdir()
        shutil.copy2(config.graph_path, temporary_paths.graph)
        temporary_paths.agents.write_text(_runtime_agents_text(), encoding="utf-8")
        memory_source = _read_graph_memory(config.memory_path)
        memory = instantiate_memory(memory_source, execution_id=config.execution_id, graph_id=graph["graph_metadata"]["graph_id"])
        temporary_paths.memory.write_bytes(memory.encode("utf-8"))
        history = initialize_node_history(graph, execution_id=config.execution_id, created_at=config.created_at)
        temporary_paths.node_history.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        if config.inputs_path is not None:
            _copy_inputs(config.inputs_path, temporary_paths.inputs)
        validate_workspace(temporary_paths, execution_id=config.execution_id, graph_schema_path=config.graph_schema_path, history_schema_path=config.history_schema_path)
        temporary_root.rename(workspace_root)
    except Exception:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise
    return _workspace_paths(workspace_root)


def instantiate_memory(source: str, execution_id: str, graph_id: str) -> str:
    """Create runtime memory from the reviewed graph-bound memory.md."""

    lines = source.splitlines()
    if "# Runtime Memory" not in lines or "## Metadata" not in lines or "## Agent working memory" not in lines:
        raise WorkspaceError("Graph-bound memory.md must contain Runtime Memory, Metadata, and Agent working memory headings.")
    metadata = _memory_metadata(lines)
    if metadata["Memory format"][1] != "1.0.0":
        raise WorkspaceError("Graph-bound memory.md must use memory format 1.0.0.")
    if metadata["Graph ID"][1] != graph_id:
        raise WorkspaceError(f"Graph-bound memory.md graph ID {metadata['Graph ID'][1]!r} does not match runtime graph {graph_id!r}.")
    execution_index, source_execution_id = metadata["Execution ID"]
    if source_execution_id != "<execution_id>":
        raise WorkspaceError("Graph-bound memory.md must contain `<execution_id>` as its execution ID.")
    execution_line = lines[execution_index]
    initialized_line = execution_line.replace("<execution_id>", execution_id, 1)
    return source.replace(execution_line, initialized_line, 1)


def initialize_node_history(graph: dict[str, Any], execution_id: str, created_at: datetime | None = None) -> dict[str, Any]:
    """Create an empty node-history document pinned to one graph."""

    timestamp = created_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        raise WorkspaceError("created_at must include timezone information.")
    metadata = graph["graph_metadata"]
    return {
        "history_metadata": {
            "schema_version": "1.0.0",
            "execution_id": execution_id,
            "graph_id": metadata["graph_id"],
            "graph_version": metadata["graph_version"],
            "graph_hash": canonical_graph_hash(graph),
            "created_at": timestamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        },
        "entries": [],
    }


def validate_workspace(paths: WorkspacePaths, execution_id: str, graph_schema_path: Path = DEFAULT_GRAPH_SCHEMA, history_schema_path: Path = DEFAULT_HISTORY_SCHEMA) -> None:
    """Validate required workspace files and their initial identities."""

    required = [paths.graph, paths.agents, paths.memory, paths.node_history, paths.inputs]
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        raise WorkspaceError(f"Workspace paths are missing: {', '.join(missing)}")
    try:
        graph = load_and_validate_graph(paths.graph, schema_path=graph_schema_path)
    except GraphValidationError as error:
        raise WorkspaceError(f"Workspace graph is invalid: {error}") from error
    history = _load_json_object(paths.node_history)
    history_schema = _load_json_object(history_schema_path)
    errors = sorted(Draft202012Validator(history_schema, format_checker=FormatChecker()).iter_errors(history), key=lambda error: (error.json_path, error.message))
    if errors:
        messages = "; ".join(f"{error.json_path}: {error.message}" for error in errors)
        raise WorkspaceError(f"Node history is invalid: {messages}")
    metadata = history["history_metadata"]
    graph_metadata = graph["graph_metadata"]
    expected = {
        "execution_id": execution_id,
        "graph_id": graph_metadata["graph_id"],
        "graph_version": graph_metadata["graph_version"],
        "graph_hash": canonical_graph_hash(graph),
    }
    mismatches = [name for name, value in expected.items() if metadata.get(name) != value]
    if mismatches:
        raise WorkspaceError(f"Node-history metadata does not match the workspace: {', '.join(mismatches)}")
    validate_memory(paths.memory.read_text(encoding="utf-8"), execution_id=execution_id, graph_id=graph_metadata["graph_id"])


def validate_memory(memory: str, execution_id: str, graph_id: str) -> None:
    """Validate the required memory headings and initialized metadata."""

    lines = memory.splitlines()
    required_headings = {"# Runtime Memory", "## Metadata", "## Agent working memory"}
    missing = sorted(required_headings - set(lines))
    if missing:
        raise WorkspaceError(f"Memory is missing required content: {', '.join(missing)}")
    metadata = _memory_metadata(lines)
    expected = {"Memory format": "1.0.0", "Execution ID": execution_id, "Graph ID": graph_id}
    mismatches = [name for name, value in expected.items() if metadata[name][1] != value]
    if mismatches:
        raise WorkspaceError(f"Memory metadata does not match the execution: {', '.join(mismatches)}")


def _workspace_paths(root: Path) -> WorkspacePaths:
    return WorkspacePaths(root=root, graph=root / "graph.json", agents=root / "AGENTS.md", memory=root / "memory.md", node_history=root / "node-history.json", inputs=root / "inputs")


def _memory_metadata(lines: list[str]) -> dict[str, tuple[int, str]]:
    prefixes = {name: f"- {name}:" for name in ("Memory format", "Execution ID", "Graph ID")}
    found: dict[str, list[tuple[int, str]]] = {name: [] for name in prefixes}
    for index, line in enumerate(lines):
        for name, prefix in prefixes.items():
            if line.startswith(prefix):
                value = line[len(prefix) :].strip().strip("`")
                found[name].append((index, value))
    invalid = [name for name, values in found.items() if len(values) != 1]
    if invalid:
        raise WorkspaceError(f"Graph-bound memory.md must contain each metadata field exactly once: {', '.join(invalid)}")
    return {name: values[0] for name, values in found.items()}


def _validate_execution_id(execution_id: str) -> None:
    if not SAFE_PATH_SEGMENT.fullmatch(execution_id) or execution_id in {".", ".."}:
        raise WorkspaceError("execution_id must be one safe path segment containing letters, numbers, dots, underscores, or hyphens.")


def _runtime_agents_text() -> str:
    return files("policy_graph_executor.agent").joinpath("AGENTS.md").read_text(encoding="utf-8")


def _read_graph_memory(path: Path) -> str:
    if path.name != "memory.md":
        raise WorkspaceError(f"Graph-bound memory file must be named memory.md: {path}")
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeError) as error:
        raise WorkspaceError(f"Cannot load graph-bound memory.md {path}: {error}") from error


def _copy_inputs(source: Path, target: Path) -> None:
    if not source.is_dir():
        raise WorkspaceError(f"inputs_path must be a directory: {source}")
    symlinks = [path for path in source.rglob("*") if path.is_symlink()]
    if symlinks:
        raise WorkspaceError(f"Input directories must not contain symbolic links: {symlinks[0]}")
    for child in source.iterdir():
        destination = target / child.name
        if child.is_dir():
            shutil.copytree(child, destination)
        elif child.is_file():
            shutil.copy2(child, destination)
        else:
            raise WorkspaceError(f"Unsupported input path: {child}")


def _load_json_object(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise WorkspaceError(f"Cannot load JSON object {path}: {error}") from error
    if not isinstance(value, dict):
        raise WorkspaceError(f"JSON document must be an object: {path}")
    return value
