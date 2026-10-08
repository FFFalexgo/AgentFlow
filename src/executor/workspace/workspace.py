"""Execution workspace aggregate and lifecycle."""

import json
import mimetypes
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from typing import Any, ClassVar

from executor.graph import PolicyGraph
from executor.workspace.history import HistorySession
from executor.middleware.memory import MemoryFormat, MemoryStore
from executor.request import (
    MAX_DOCUMENT_BYTES,
    RequestDocument,
    RunRequest,
    list_request_documents,
    read_request_document,
)
from executor.settings import DEFAULT_WORKSPACE_STORE_ROOT
from executor.validation import validate_relative_path

SAFE_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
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
    MANIFEST_FILENAME: ClassVar[str] = "file-manifest.json"
    COMPLETE_MARKER_FILENAME: ClassVar[str] = ".complete"
    COMPLETE_MARKER_CONTENT: ClassVar[str] = "workspace-complete\n"

    execution_id: str
    root: Path
    graph: PolicyGraph
    history: HistorySession
    skills: dict[str, Path] = field(default_factory=dict)
    request_documents: tuple[RequestDocument, ...] = ()
    request_record: dict[str, Any] = field(default_factory=dict)
    enable_copies: bool = True
    memory_format: MemoryFormat = "md"
    

    @property
    def agents_directory(self) -> Path:
        """Return the directory containing agent-specific system prompts."""

        return self.root / self.AGENTS_DIRECTORY_NAME

    @property
    def executor_prompt_path(self) -> Path:
        """Return the executor agent's system prompt path."""

        if self.enable_copies:
            return self.agents_directory / self.EXECUTOR_PROMPT_FILENAME
        return Path(
            str(
                files("executor").joinpath(
                    "guidance", self.EXECUTOR_PROMPT_FILENAME
                )
            )
        )

    @property
    def manifest_path(self) -> Path:
        """Return the run-folder file manifest path."""

        return self.root / self.MANIFEST_FILENAME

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
    def memory_store(self) -> MemoryStore:
        """Return a locked store for this workspace's execution memory.

        Construction is cheap: `MemoryStore` only resolves the process-wide
        lock for `memory_path`, shared by every store built against it.
        """

        return MemoryStore(self.memory_path, format=self.memory_format)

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

    def _resource_base(self) -> Path | None:
        """Return the directory that physically holds resource files."""

        if self.enable_copies:
            return self.resources_directory
        return self.graph.resources_directory

    @property
    def source_root(self) -> Path:
        """Return the directory hook and tool class references resolve against."""

        if self.enable_copies:
            return self.audit_directory
        return self.graph.package_root

    def list_resources(self) -> list[dict[str, Any]]:
        """List graph resources for deterministic hook code."""

        base = self._resource_base()
        if base is None:
            return []
        return [
            {
                "path": path.relative_to(base).as_posix(),
                "size": path.stat().st_size,
            }
            for path in sorted(base.rglob("*"))
            if path.is_file() and not path.is_symlink()
        ]

    def read_resource(
        self,
        relative_path: str,
        offset: int = 0,
        limit: int = 16_000,
    ) -> bytes:
        """Read one bounded graph-resource range for deterministic hooks."""

        if offset < 0:
            raise WorkspaceError("offset must not be negative")
        if limit < 1 or limit > MAX_RESOURCE_READ_BYTES:
            raise WorkspaceError(
                f"limit must be between 1 and {MAX_RESOURCE_READ_BYTES} bytes"
            )
        base = self._resource_base()
        if base is None:
            raise WorkspaceError(f"Workspace file does not exist: {relative_path}")
        path = _bounded_workspace_path(
            base,
            relative_path,
        )
        with path.open("rb") as stream:
            stream.seek(offset)
            return stream.read(limit)

    def resource_documents(self) -> tuple[RequestDocument, ...]:
        """Return graph resources as documents for the agent-facing tools.

        Resources are read-only reference data (e.g. CRA rate tables) copied
        into the workspace from the policy package. Modeling them as
        RequestDocument lets node agents read them through the same bounded
        read_request_document tool used for uploaded evidence, with the same
        per-node/session re-read caps, instead of an unbounded filesystem
        read.
        """

        base = self._resource_base()
        if base is None:
            return ()
        return tuple(
            RequestDocument(
                name=item["path"],
                media_type=(
                    mimetypes.guess_type(item["path"])[0] or "text/plain"
                ),
                value=base / item["path"],
            )
            for item in self.list_resources()
        )

    def require_request_documents(self) -> None:
        """Fail when ephemeral request documents are unavailable."""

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

    def list_request_documents(self) -> list[dict[str, Any]]:
        """List the request documents available to this workspace."""

        self.require_request_documents()
        return list_request_documents(self.request_documents)

    def read_request_document(self, reference: str) -> bytes:
        """Read one complete request document from this workspace."""

        self.require_request_documents()
        return read_request_document(self.request_documents, reference)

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
        graph: PolicyGraph,
        request: RunRequest,
        workspace_store_root: str | Path | None = None,
        enable_copies: bool = True,
    ) -> "ExecutionWorkspace":
        """Create and return one new execution workspace."""

        skills = _initialize_skills(graph.skills_directory)
        execution_id = datetime.now(timezone.utc).strftime("exec_%Y%m%d_%H%M%S")
        store_root = (
            DEFAULT_WORKSPACE_STORE_ROOT
            if workspace_store_root is None
            else Path(workspace_store_root)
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
        except OSError as error:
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
        manifest_path = workspace_root / cls.MANIFEST_FILENAME
        complete_marker_path = workspace_root / cls.COMPLETE_MARKER_FILENAME

        try:
            audit_directory = workspace_root / cls.AUDIT_DIRECTORY_NAME
            audit_directory.mkdir()
            if enable_copies:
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
                source_paths = {
                    *graph.hook_source_paths(),
                    *graph.tool_source_paths(),
                }
                for source in sorted(source_paths, key=str):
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
                raise ValueError(
                    "The policy graph package memory.md must contain exactly "
                    "one <execution_id> placeholder."
                )
            memory_path.write_bytes(
                memory.replace(placeholder, execution_id.encode("utf-8"))
            )
            if enable_copies:
                if graph.resources_directory is not None:
                    shutil.copytree(
                        graph.resources_directory,
                        resources_directory,
                        dirs_exist_ok=True,
                    )
                request_documents = _materialize_request(
                    request,
                    request_directory,
                )
            else:
                request_documents = _reference_request(request)
            history = HistorySession.initialize(
                history_path,
                execution_id=execution_id,
                graph=graph,
            )
            _write_manifest(
                manifest_path,
                execution_id=execution_id,
                graph=graph,
                request=request,
                enable_copies=enable_copies,
                skills=skills,
            )
            complete_marker_path.write_text(
                cls.COMPLETE_MARKER_CONTENT,
                encoding="utf-8",
            )
        except (OSError, ValueError) as error:
            raise WorkspaceError(
                "Workspace initialization failed; the incomplete workspace "
                f"was retained at {workspace_root}. Cause: {error}"
            ) from error

        workspace = cls(
            execution_id=execution_id,
            root=workspace_root,
            graph=graph,
            history=history,
            skills=skills,
            request_documents=request_documents,
            request_record=request.metadata(retained=enable_copies),
            enable_copies=enable_copies,
        )
        return workspace

    @classmethod
    def load(
        cls,
        root: Path,
        *,
        graph: PolicyGraph,
        request: RunRequest | None = None,
    ) -> "ExecutionWorkspace":
        """Load one complete workspace using its original graph package."""

        skills = _initialize_skills(graph.skills_directory)
        workspace_root = root.resolve()
        execution_id = workspace_root.name
        if not cls._has_complete_marker(workspace_root):
            raise WorkspaceError(
                f"Execution workspace is incomplete: {workspace_root}"
            )
        manifest = _load_manifest(workspace_root / cls.MANIFEST_FILENAME)
        enable_copies = True if manifest is None else manifest["enable_copies"]
        if enable_copies:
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
        else:
            required_paths = [
                workspace_root / cls.AUDIT_DIRECTORY_NAME,
                workspace_root / cls.MEMORY_FILENAME,
                workspace_root / cls.HISTORY_FILENAME,
                workspace_root / cls.MANIFEST_FILENAME,
            ]
        missing = [str(path) for path in required_paths if not path.exists()]
        if missing:
            raise WorkspaceError(
                f"Complete workspace paths are missing: {', '.join(missing)}"
            )
        if enable_copies:
            request_record = _load_request_record(
                workspace_root
                / cls.REQUEST_DIRECTORY_NAME
                / cls.REQUEST_FILENAME
            )
        else:
            request_record = _validate_request_record(manifest["request"])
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
        workspace = cls(
            execution_id=execution_id,
            root=workspace_root,
            graph=graph,
            history=history,
            skills=skills,
            request_documents=request_documents,
            request_record=request_record,
            enable_copies=enable_copies,
        )
        return workspace


def _reference_request(request: RunRequest) -> tuple[RequestDocument, ...]:
    """Keep request documents at their source paths without copying."""

    for document in request.documents:
        if isinstance(document.value, bytes):
            raise WorkspaceError(
                "enable_copies=False requires path-backed request documents; "
                f"in-memory document has no source path: {document.name}"
            )
    return request.documents


def _write_manifest(
    manifest_path: Path,
    *,
    execution_id: str,
    graph: PolicyGraph,
    request: RunRequest,
    enable_copies: bool,
    skills: dict[str, Path],
) -> None:
    """Write the run-folder manifest recording enable_copies and sources.

    A non-copying workspace needs this record to resolve the original policy
    package and request document paths that would otherwise be found by
    copies inside the run folder.
    """

    manifest = {
        "enable_copies": enable_copies,
        "execution_id": execution_id,
        "sources": {
            "graph": str(graph.graph_path),
            "overlay": (
                str(graph.overlay_path)
                if graph.overlay_path is not None
                else None
            ),
            "memory_template": str(graph.memory_template_path),
            "resources_directory": (
                str(graph.resources_directory)
                if graph.resources_directory is not None
                else None
            ),
            "hooks": [str(path) for path in graph.hook_source_paths()],
            "tools": [str(path) for path in graph.tool_source_paths()],
            "skills": {name: str(path) for name, path in skills.items()},
            "executor_prompt": str(
                files("executor").joinpath("guidance", "executor.md")
            ),
        },
        "request": request.metadata(retained=enable_copies),
    }
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _load_manifest(path: Path) -> dict[str, Any] | None:
    """Load the run-folder manifest, or None for workspaces created before it.

    A missing manifest is treated as enable_copies=True, matching the only
    behavior workspaces without this file could have had.
    """

    if not path.exists():
        return None
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise WorkspaceError(f"Cannot load file manifest: {path}") from error
    if not isinstance(manifest, dict):
        raise WorkspaceError("Unsupported file manifest structure")
    if not isinstance(manifest.get("enable_copies"), bool):
        raise WorkspaceError("File manifest enable_copies must be a boolean")
    if not manifest["enable_copies"]:
        manifest["request"] = _validate_request_record(manifest.get("request"))
    return manifest


def _materialize_request(
    request: RunRequest,
    request_directory: Path,
) -> tuple[RequestDocument, ...]:
    request_path = request_directory / ExecutionWorkspace.REQUEST_FILENAME
    request_path.write_text(
        json.dumps(
            request.metadata(retained=True),
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )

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
    return _validate_request_record(record)


def _validate_request_record(record: Any) -> dict[str, Any]:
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
        if supplied_request is not None:
            persisted_request = {
                key: record[key]
                for key in ("text", "retain_documents", "documents")
            }
            if supplied_request.metadata(retained=False) != persisted_request:
                raise WorkspaceError("Supplied request does not match workspace metadata")
            return supplied_request.documents
        # Reconstruct documents from persisted source paths
        documents: list[RequestDocument] = []
        for item in record["documents"]:
            source_path = item.get("source_path")
            if source_path is None:
                # No path to reconstruct from (e.g. an in-memory byte
                # upload); defer to require_request_documents() so access
                # fails lazily and prompts a resupply.
                continue
            path = Path(source_path)
            if not path.is_file():
                raise WorkspaceError(
                    f"Source path for request document '{item['name']}' "
                    f"does not exist: {source_path}"
                )
            documents.append(
                RequestDocument(
                    name=item["name"],
                    media_type=item["media_type"],
                    value=path,
                )
            )
        return tuple(documents)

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


def _initialize_skills(skills_directory: Path) -> dict[str, Path]:
    """Validate and index the policy package's skills once."""

    if not skills_directory.exists():
        return {}
    if skills_directory.is_symlink() or not skills_directory.is_dir():
        raise WorkspaceError(
            f"Skills path must be a real directory: {skills_directory}"
        )

    skills: dict[str, Path] = {}
    for directory in sorted(skills_directory.iterdir(), key=lambda path: path.name):
        if (
            not SAFE_PATH_SEGMENT.fullmatch(directory.name)
            or directory.is_symlink()
            or not directory.is_dir()
        ):
            raise WorkspaceError(f"Invalid skill directory: {directory}")
        skill_file = directory / "SKILL.md"
        if skill_file.is_symlink() or not skill_file.is_file():
            raise WorkspaceError(
                f"Skill is missing a valid SKILL.md: {directory.name!r}"
            )
        skills[directory.name] = directory.resolve()
    return skills
