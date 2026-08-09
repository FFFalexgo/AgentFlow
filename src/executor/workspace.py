"""Execution workspace aggregate and lifecycle."""

import json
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
from executor.request import (
    MAX_DOCUMENT_BYTES,
    MAX_TEXT_CHUNK_BYTES,
    RequestDocument,
    RunRequest,
)
from executor.validation import validate_relative_path

SAFE_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SKILL_REF = re.compile(
    r"^skill://([A-Za-z0-9][A-Za-z0-9._-]*)@([^/]+)$"
)
SKILL_FRONTMATTER = re.compile(r"^---\s*\n(.*?)\n---(?:\s*\n|$)", re.DOTALL)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_WORKSPACE_STORE_ROOT = PROJECT_ROOT / "runtime"
MAX_RESOURCE_READ_BYTES = 20 * 1024 * 1024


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
    RESOURCES_DIRECTORY_NAME: ClassVar[str] = "resources"
    REQUEST_DIRECTORY_NAME: ClassVar[str] = "request"
    REQUEST_FILES_DIRECTORY_NAME: ClassVar[str] = "files"
    REQUEST_FILENAME: ClassVar[str] = "request.json"
    COMPLETE_MARKER_FILENAME: ClassVar[str] = ".complete"
    COMPLETE_MARKER_CONTENT: ClassVar[str] = "workspace-complete\n"

    execution_id: str
    root: Path
    graph: PolicyGraph
    history: HistorySession
    skill_directories: dict[str, Path] = field(default_factory=dict)
    request_documents: tuple[RequestDocument, ...] = ()
    request_record: dict[str, Any] = field(default_factory=dict)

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
    def resources_directory(self) -> Path:
        """Return the execution's copied graph resources."""

        return self.root / self.RESOURCES_DIRECTORY_NAME

    @property
    def request_directory(self) -> Path:
        """Return the execution request metadata directory."""

        return self.root / self.REQUEST_DIRECTORY_NAME

    @property
    def request_files_directory(self) -> Path:
        """Return the optional retained request-document directory."""

        return self.request_directory / self.REQUEST_FILES_DIRECTORY_NAME

    @property
    def request_path(self) -> Path:
        """Return the sanitized durable request record path."""

        return self.request_directory / self.REQUEST_FILENAME

    def list_resources(self) -> list[dict[str, Any]]:
        """List copied graph resources for deterministic hook code."""

        return [
            {
                "path": path.relative_to(self.resources_directory).as_posix(),
                "size": path.stat().st_size,
            }
            for path in sorted(self.resources_directory.rglob("*"))
            if path.is_file() and not path.is_symlink()
        ]

    def read_resource(
        self,
        relative_path: str,
        offset: int = 0,
        limit: int = 16_000,
    ) -> bytes:
        """Read one bounded graph-resource range for deterministic hooks."""

        path = _bounded_workspace_path(
            self.resources_directory,
            relative_path,
        )
        return _read_bounded(
            path,
            offset,
            limit,
            max_limit=MAX_RESOURCE_READ_BYTES,
        )

    def list_request_documents(self) -> list[dict[str, Any]]:
        """List sanitized request documents for deterministic hook code."""

        return [dict(item) for item in self.request_record["documents"]]

    def read_request_document(
        self,
        relative_path: str,
        offset: int = 0,
        limit: int = 16_000,
    ) -> bytes:
        """Read one bounded request-document range for deterministic hooks."""

        validate_relative_path(relative_path)
        document = next(
            (
                item
                for item in self.request_documents
                if item.reference == relative_path
            ),
            None,
        )
        if document is None:
            raise WorkspaceError(
                f"Request document is unavailable: {relative_path}"
            )
        _validate_read_bounds(offset, limit)
        data = document.read(offset, limit)
        return data[:limit]

    def require_request_documents(self) -> None:
        """Fail before model use when ephemeral documents are unavailable."""

        expected = {
            item["name"] for item in self.request_record["documents"]
        }
        available = {item.name for item in self.request_documents}
        missing = sorted(expected - available)
        if missing:
            raise WorkspaceError(
                "Ephemeral request documents must be supplied again: "
                + ", ".join(missing)
            )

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
        graph: PolicyGraph,
        request: RunRequest,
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
        resources_directory = workspace_root / cls.RESOURCES_DIRECTORY_NAME
        request_directory = workspace_root / cls.REQUEST_DIRECTORY_NAME
        complete_marker_path = workspace_root / cls.COMPLETE_MARKER_FILENAME

        try:
            audit_directory = workspace_root / cls.AUDIT_DIRECTORY_NAME
            audit_directory.mkdir()
            agents_directory.mkdir()
            resources_directory.mkdir()
            request_directory.mkdir()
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
            _copy_resources(graph.resources_directory, resources_directory)
            request_documents = _materialize_request(
                request,
                request_directory,
            )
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
            request_documents=request_documents,
            request_record=request.metadata(),
        )

    @classmethod
    def load(
        cls,
        root: Path,
        *,
        execution_id: str,
        graph: PolicyGraph,
        request: RunRequest | None = None,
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
        if (
            (workspace_root / "inputs").exists()
            and not (workspace_root / cls.REQUEST_DIRECTORY_NAME).exists()
        ):
            raise WorkspaceError(
                "Unsupported legacy workspace layout with inputs/; "
                "initialize a new execution workspace."
            )

        required_paths = [
            workspace_root
            / cls.AGENTS_DIRECTORY_NAME
            / cls.EXECUTOR_PROMPT_FILENAME,
            workspace_root / cls.AUDIT_DIRECTORY_NAME,
            workspace_root / cls.MEMORY_FILENAME,
            workspace_root / cls.HISTORY_FILENAME,
            workspace_root / cls.RESOURCES_DIRECTORY_NAME,
            workspace_root / cls.REQUEST_DIRECTORY_NAME,
            workspace_root
            / cls.REQUEST_DIRECTORY_NAME
            / cls.REQUEST_FILENAME,
        ]
        missing = [str(path) for path in required_paths if not path.exists()]
        if missing:
            raise WorkspaceError(
                f"Complete workspace paths are missing: {', '.join(missing)}"
            )
        _validate_audit_snapshots(workspace_root, graph)
        request_record = _load_request_record(
            workspace_root / cls.REQUEST_DIRECTORY_NAME / cls.REQUEST_FILENAME
        )
        request_documents = _load_request_documents(
            workspace_root / cls.REQUEST_DIRECTORY_NAME,
            request_record,
            request,
        )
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
            request_documents=request_documents,
            request_record=request_record,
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


def _copy_resources(source: Path | None, target: Path) -> None:
    if source is None:
        return
    for path in source.rglob("*"):
        relative = path.relative_to(source)
        destination = target / relative
        if path.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        elif path.is_file():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)


def _materialize_request(
    request: RunRequest,
    request_directory: Path,
) -> tuple[RequestDocument, ...]:
    request_path = request_directory / ExecutionWorkspace.REQUEST_FILENAME
    request_path.write_text(
        json.dumps(request.metadata(), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    if not request.retain_documents:
        return request.documents

    files_directory = request_directory / (
        ExecutionWorkspace.REQUEST_FILES_DIRECTORY_NAME
    )
    retained: list[RequestDocument] = []
    if request.documents:
        files_directory.mkdir()
    for document in request.documents:
        destination = files_directory / document.name
        if isinstance(document.value, bytes):
            destination.write_bytes(document.value)
        else:
            shutil.copy2(document.value, destination)
        retained.append(
            RequestDocument(
                name=document.name,
                media_type=document.media_type,
                value=destination,
            )
        )
    return tuple(retained)


def _load_request_record(path: Path) -> dict[str, Any]:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise WorkspaceError(f"Cannot load request record: {path}") from error

    if not isinstance(record, dict):
        raise WorkspaceError("Unsupported request record structure")
    text = record.get("text")
    retained = record.get("retain_documents")
    documents = record.get("documents")
    if not isinstance(text, str):
        raise WorkspaceError("Request text must be a string")
    if not isinstance(retained, bool):
        raise WorkspaceError("retain_documents must be a boolean")
    if not isinstance(documents, list):
        raise WorkspaceError("Request documents must be a list")
    if "messages" in record and not isinstance(record["messages"], list):
        raise WorkspaceError("Request messages must be a list")
    if not text.strip() and not documents:
        raise WorkspaceError("A request record requires text or documents")

    names: set[str] = set()
    for item in documents:
        if not isinstance(item, dict):
            raise WorkspaceError("Request document metadata must be an object")
        name = item.get("name")
        media_type = item.get("media_type")
        size = item.get("size")
        if not isinstance(name, str) or not isinstance(media_type, str):
            raise WorkspaceError("Invalid request document metadata")
        if not isinstance(size, int) or isinstance(size, bool):
            raise WorkspaceError("Invalid request document size")
        if size < 0 or size > MAX_DOCUMENT_BYTES:
            raise WorkspaceError("Invalid request document size")

        normalized_name = name.casefold()
        if normalized_name in names:
            raise WorkspaceError("Duplicate request document name")
        names.add(normalized_name)

        try:
            RequestDocument(name=name, media_type=media_type, value=b"")
        except ValueError as error:
            raise WorkspaceError("Invalid request document metadata") from error
        if retained and item.get("path") != f"files/{name}":
            raise WorkspaceError("Invalid retained request document path")

    return record


def _load_request_documents(
    request_directory: Path,
    record: dict[str, Any],
    supplied_request: RunRequest | None,
) -> tuple[RequestDocument, ...]:
    retained = record["retain_documents"]
    if not retained:
        if supplied_request is None:
            return ()
        if supplied_request.retain_documents:
            raise WorkspaceError(
                "Supplied request storage does not match workspace"
            )
        persisted_request = {
            key: record[key]
            for key in ("text", "retain_documents", "documents")
        }
        if supplied_request.metadata() != persisted_request:
            raise WorkspaceError("Supplied request does not match workspace metadata")
        return supplied_request.documents

    documents: list[RequestDocument] = []
    for item in record["documents"]:
        path = _bounded_workspace_path(request_directory, item["path"])
        if path.stat().st_size != item["size"]:
            raise WorkspaceError(
                f"Retained request document size does not match metadata: {item['name']}"
            )
        documents.append(
            RequestDocument(
                name=item["name"],
                media_type=item["media_type"],
                value=path,
            )
        )
    return tuple(documents)


def _bounded_workspace_path(root: Path, relative_path: str) -> Path:
    parts = validate_relative_path(relative_path).parts
    resolved_root = root.resolve()
    candidate = resolved_root.joinpath(*parts)
    current = resolved_root
    for part in parts:
        current /= part
        if current.is_symlink():
            raise WorkspaceError(
                f"Workspace file must not use symbolic links: {relative_path}"
            )
    path = candidate.resolve()
    if (
        candidate.is_symlink()
        or not path.is_relative_to(resolved_root)
        or not path.is_file()
    ):
        raise WorkspaceError(f"Workspace file does not exist: {relative_path}")
    return path
def _validate_read_bounds(offset: int, limit: int) -> None:
    if offset < 0:
        raise WorkspaceError("offset must not be negative")
    if limit < 1 or limit > MAX_TEXT_CHUNK_BYTES:
        raise WorkspaceError(
            f"limit must be between 1 and {MAX_TEXT_CHUNK_BYTES} bytes"
        )


def _read_bounded(
    path: Path,
    offset: int,
    limit: int,
    *,
    max_limit: int = MAX_TEXT_CHUNK_BYTES,
) -> bytes:
    if offset < 0 or limit < 1 or limit > max_limit:
        raise WorkspaceError(
            f"offset must be non-negative and limit at most {max_limit} bytes"
        )
    with path.open("rb") as stream:
        stream.seek(offset)
        return stream.read(limit)


def _resolve_skill_directories(
    directories: Mapping[str, Path],
) -> dict[str, Path]:
    resolved_directories: dict[str, Path] = {}
    configured_names: set[str] = set()
    for ref, source in directories.items():
        name, _ = _skill_identity(ref)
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
