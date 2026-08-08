"""Execution workspace aggregate and lifecycle."""

import re
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from importlib.resources import files
from pathlib import Path
from typing import Any, ClassVar

import yaml

from executor.graph import PolicyGraph
from executor.history import HistorySession

SAFE_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SKILL_REF = re.compile(
    r"^skill://([A-Za-z0-9][A-Za-z0-9._-]*)@([^/]+)$"
)
SKILL_FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---(?:\s*\n|$)", re.DOTALL)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORKSPACE_STORE_ROOT = PROJECT_ROOT / "runtime"


class WorkspaceError(ValueError):
    """Raised when a workspace cannot be initialized or loaded."""


@dataclass(slots=True)
class ExecutionWorkspace:
    """Aggregate root for one graph execution workspace."""

    AGENTS_DIRECTORY_NAME: ClassVar[str] = ".agents"
    AUDIT_DIRECTORY_NAME: ClassVar[str] = "audit"
    EXECUTOR_PROMPT_FILENAME: ClassVar[str] = "executor.md"
    LANGGRAPH_CHECKPOINTS_FILENAME: ClassVar[str] = (
        "langgraph-checkpoints.sqlite"
    )
    MEMORY_FILENAME: ClassVar[str] = "memory.md"
    HISTORY_FILENAME: ClassVar[str] = "node-history.json"
    INPUTS_DIRECTORY_NAME: ClassVar[str] = "inputs"
    COMPLETE_MARKER_FILENAME: ClassVar[str] = ".complete"
    COMPLETE_MARKER_CONTENT: ClassVar[str] = "workspace-complete\n"

    execution_id: str
    root: Path
    graph: PolicyGraph
    history: HistorySession
    skill_directories: dict[str, Path] = field(default_factory=dict)

    @property
    def agents_directory(self) -> Path:
        """Return the directory containing agent-specific system prompts."""

        return self.root / self.AGENTS_DIRECTORY_NAME

    @property
    def executor_prompt_path(self) -> Path:
        """Return the executor agent's system prompt path."""

        return self.agents_directory / self.EXECUTOR_PROMPT_FILENAME

    @property
    def audit_directory(self) -> Path:
        """Return the directory containing execution audit material."""

        return self.root / self.AUDIT_DIRECTORY_NAME

    @property
    def raw_checkpoints_path(self) -> Path:
        """Return the raw LangGraph checkpoint database path."""

        return self.audit_directory / self.LANGGRAPH_CHECKPOINTS_FILENAME

    @property
    def memory_path(self) -> Path:
        """Return the shared writable execution memory path."""

        return self.root / self.MEMORY_FILENAME

    @property
    def history_path(self) -> Path:
        """Return the executor-owned node history path."""

        return self.root / self.HISTORY_FILENAME

    @property
    def inputs_directory(self) -> Path:
        """Return the copied execution inputs directory."""

        return self.root / self.INPUTS_DIRECTORY_NAME

    @property
    def skills_directory(self) -> Path:
        """Return the policy package's default native skills directory."""

        return self.graph.skills_directory

    def validate_skill_bindings(
        self,
        bindings: Sequence[Mapping[str, Any]],
    ) -> None:
        """Validate node bindings against configured skill sources."""

        for binding in bindings:
            ref = binding["ref"]
            _, expected_version = _skill_identity(ref)
            skill_file = self.skill_directory(ref) / "SKILL.md"
            if not skill_file.is_file():
                raise WorkspaceError(
                    f"Configured skill does not exist for binding {ref!r}: "
                    f"{skill_file}"
                )
            actual_version = _skill_version(skill_file)
            if (
                actual_version is not None
                and actual_version != expected_version
            ):
                raise WorkspaceError(
                    f"Skill version mismatch for binding {ref!r}: "
                    f"SKILL.md declares {actual_version!r}."
                )

    def skill_directory(self, ref: str) -> Path:
        """Return the real directory for one configured skill binding."""

        name, _ = _skill_identity(ref)
        source = self.skill_directories.get(ref, self.skills_directory)
        return source / name

    @property
    def complete_marker_path(self) -> Path:
        """Return the workspace completion marker path."""

        return self.root / self.COMPLETE_MARKER_FILENAME

    @classmethod
    def _has_complete_marker(cls, workspace_root: Path) -> bool:
        """Return whether a workspace has the valid completion marker."""

        marker = workspace_root / cls.COMPLETE_MARKER_FILENAME
        try:
            return marker.read_text(encoding="utf-8") == (
                cls.COMPLETE_MARKER_CONTENT
            )
        except (OSError, UnicodeError):
            return False

    @classmethod
    def initialize(
        cls,
        *,
        execution_id: str,
        source_inputs_directory: Path,
        graph: PolicyGraph,
        workspace_store_root: str | Path | None = None,
        skill_directories: Mapping[str, Path] | None = None,
    ) -> "ExecutionWorkspace":
        """Create and return one new execution workspace."""

        _validate_execution_id(execution_id)
        store_root = (
            DEFAULT_WORKSPACE_STORE_ROOT
            if workspace_store_root is None
            else Path(workspace_store_root)
        )
        resolved_skill_directories = _resolve_skill_directories(
            skill_directories or {}
        )
        policy_root = store_root.resolve() / graph.policy_id
        workspace_root = policy_root / execution_id
        if workspace_root.exists():
            state = (
                "complete"
                if cls._has_complete_marker(workspace_root)
                else "incomplete"
            )
            raise WorkspaceError(
                f"Execution workspace already exists and is {state}: "
                f"{workspace_root}"
            )
        policy_root.mkdir(parents=True, exist_ok=True)
        try:
            workspace_root.mkdir()
        except Exception as error:
            raise WorkspaceError(
                f"Cannot create execution workspace at {workspace_root}: "
                f"{error}"
            ) from error

        agents_directory = workspace_root / cls.AGENTS_DIRECTORY_NAME
        executor_prompt_path = agents_directory / cls.EXECUTOR_PROMPT_FILENAME
        memory_path = workspace_root / cls.MEMORY_FILENAME
        history_path = workspace_root / cls.HISTORY_FILENAME
        inputs_directory = workspace_root / cls.INPUTS_DIRECTORY_NAME
        complete_marker_path = workspace_root / cls.COMPLETE_MARKER_FILENAME

        try:
            audit_directory = workspace_root / cls.AUDIT_DIRECTORY_NAME
            audit_directory.mkdir()
            agents_directory.mkdir()
            inputs_directory.mkdir()
            shutil.copy2(
                graph.graph_path,
                audit_directory / "source-graph.json",
            )
            if graph.overlay_path is not None:
                shutil.copy2(
                    graph.overlay_path,
                    audit_directory / "source-overlay.json",
                )
            hook_sources = {
                graph.hook_source_path(node_id)
                for node_id in graph.hook_classes
            }
            for source in sorted(hook_sources, key=str):
                relative = source.relative_to(graph.package_root)
                destination = audit_directory / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
            shutil.copy2(
                graph.memory_template_path,
                audit_directory / "source-memory-template.md",
            )
            executor_prompt_path.write_text(
                files("executor")
                .joinpath("guidance", "executor.md")
                .read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            memory = graph.memory_template_path.read_bytes()
            placeholder = b"<execution_id>"
            if memory.count(placeholder) != 1:
                raise WorkspaceError(
                    "The policy graph package memory.md must contain exactly "
                    "one <execution_id> placeholder."
                )
            memory_path.write_bytes(
                memory.replace(placeholder, execution_id.encode("utf-8"))
            )
            _copy_inputs(source_inputs_directory, inputs_directory)
            history = HistorySession.initialize(
                history_path,
                execution_id=execution_id,
                graph=graph,
            )
            complete_marker_path.write_text(
                cls.COMPLETE_MARKER_CONTENT,
                encoding="utf-8",
            )
        except Exception as error:
            raise WorkspaceError(
                "Workspace initialization failed; the incomplete workspace "
                f"was retained at {workspace_root}. Cause: {error}"
            ) from error

        return cls(
            execution_id=execution_id,
            root=workspace_root,
            graph=graph,
            history=history,
            skill_directories=resolved_skill_directories,
        )

    @classmethod
    def load(
        cls,
        root: Path,
        *,
        execution_id: str,
        graph: PolicyGraph,
        skill_directories: Mapping[str, Path] | None = None,
    ) -> "ExecutionWorkspace":
        """Load one complete workspace using its original graph package."""

        _validate_execution_id(execution_id)
        resolved_skill_directories = _resolve_skill_directories(
            skill_directories or {}
        )
        workspace_root = root.resolve()
        if workspace_root.name != execution_id:
            raise WorkspaceError(
                f"Workspace directory {workspace_root.name!r} does not match "
                f"execution ID {execution_id!r}."
            )
        if workspace_root.parent.name != graph.policy_id:
            raise WorkspaceError(
                f"Workspace policy directory {workspace_root.parent.name!r} "
                f"does not match graph policy ID {graph.policy_id!r}."
            )
        if not cls._has_complete_marker(workspace_root):
            raise WorkspaceError(
                f"Execution workspace is incomplete: {workspace_root}"
            )

        required_paths = [
            workspace_root
            / cls.AGENTS_DIRECTORY_NAME
            / cls.EXECUTOR_PROMPT_FILENAME,
            workspace_root / cls.AUDIT_DIRECTORY_NAME,
            workspace_root / cls.MEMORY_FILENAME,
            workspace_root / cls.HISTORY_FILENAME,
            workspace_root / cls.INPUTS_DIRECTORY_NAME,
        ]
        missing = [str(path) for path in required_paths if not path.exists()]
        if missing:
            raise WorkspaceError(
                f"Complete workspace paths are missing: {', '.join(missing)}"
            )
        _validate_audit_snapshots(workspace_root, graph)
        history = HistorySession.load(
            workspace_root / cls.HISTORY_FILENAME,
            execution_id=execution_id,
            graph=graph,
        )
        return cls(
            execution_id=execution_id,
            root=workspace_root,
            graph=graph,
            history=history,
            skill_directories=resolved_skill_directories,
        )


def _validate_audit_snapshots(
    workspace_root: Path,
    graph: PolicyGraph,
) -> None:
    audit_directory = workspace_root / ExecutionWorkspace.AUDIT_DIRECTORY_NAME
    expected = {
        Path("source-graph.json"): graph.graph_path,
        Path("source-memory-template.md"): graph.memory_template_path,
    }
    if graph.overlay_path is not None:
        expected[Path("source-overlay.json")] = graph.overlay_path
    for node_id in graph.hook_classes:
        source = graph.hook_source_path(node_id)
        expected[source.relative_to(graph.package_root)] = source
    for relative_path, source in expected.items():
        snapshot = audit_directory / relative_path
        try:
            matches = snapshot.read_bytes() == source.read_bytes()
        except OSError as error:
            raise WorkspaceError(
                f"Cannot verify workspace audit snapshot {snapshot}: {error}"
            ) from error
        if not matches:
            raise WorkspaceError(
                f"Workspace audit snapshot does not match the original "
                f"policy graph package: {snapshot}"
            )
    unexpected_overlay = audit_directory / "source-overlay.json"
    if graph.overlay_path is None and unexpected_overlay.exists():
        raise WorkspaceError(
            "Workspace contains an overlay snapshot but the original policy "
            "graph package does not."
        )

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
            f"source_inputs_directory must be a directory: {source}"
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


def _resolve_skill_directories(
    directories: Mapping[str, Path],
) -> dict[str, Path]:
    resolved_directories: dict[str, Path] = {}
    configured_names: set[str] = set()
    for ref, source in directories.items():
        name = _skill_name(ref)
        if name in configured_names:
            raise WorkspaceError(
                f"Multiple custom skill bindings use skill name {name!r}."
            )
        resolved_source = source.resolve()
        if not resolved_source.is_dir():
            raise WorkspaceError(
                f"Custom skill directory does not exist for binding "
                f"{ref!r}: {resolved_source}"
            )
        if not (resolved_source / name / "SKILL.md").is_file():
            raise WorkspaceError(
                f"Custom skill source for binding {ref!r} does not contain "
                f"{name}/SKILL.md: {resolved_source}"
            )
        resolved_directories[ref] = resolved_source
        configured_names.add(name)
    return resolved_directories


def _skill_identity(ref: str) -> tuple[str, str]:
    match = SKILL_REF.fullmatch(ref)
    if match is None:
        raise WorkspaceError(
            f"Skill binding must use skill://<name>@<version>: {ref!r}"
        )
    return match.group(1), match.group(2)


def _skill_name(ref: str) -> str:
    return _skill_identity(ref)[0]


def _skill_version(skill_file: Path) -> str | None:
    try:
        content = skill_file.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise WorkspaceError(f"Cannot read skill metadata: {skill_file}") from error
    match = SKILL_FRONTMATTER.match(content)
    if match is None:
        return None
    try:
        frontmatter = yaml.safe_load(match.group(1))
    except yaml.YAMLError as error:
        raise WorkspaceError(
            f"Invalid YAML frontmatter in skill: {skill_file}"
        ) from error
    if not isinstance(frontmatter, dict):
        return None
    metadata = frontmatter.get("metadata")
    if not isinstance(metadata, dict) or "version" not in metadata:
        return None
    version = str(metadata["version"]).strip()
    return version or None
