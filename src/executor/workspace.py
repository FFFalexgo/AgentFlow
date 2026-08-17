"""Execution workspace aggregate and lifecycle."""

import json
import re
import shutil
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from typing import Any, ClassVar

from executor.graph import PolicyGraph
from executor.history import HistorySession
from executor.request import (
    MAX_DOCUMENT_BYTES,
    RequestDocument,
    RunRequest,
    list_request_documents,
    read_request_document,
)
from executor.usage import ModelCall
from executor.utils import atomic_append_jsonl, atomic_write_json
from executor.validation import validate_relative_path

SAFE_PATH_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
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
    RUNTIME_STATE_FILENAME: ClassVar[str] = "runtime-state.json"
    HISTORY_FILENAME: ClassVar[str] = "node-history.json"
    MODEL_CALLS_FILENAME: ClassVar[str] = "model-calls.jsonl"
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
    skills: dict[str, Path] = field(default_factory=dict)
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
    def runtime_state_path(self) -> Path:
        """Return the executor-owned cross-node runtime state path."""

        return self.root / self.RUNTIME_STATE_FILENAME

    def runtime_state(self) -> dict[str, Any]:
        """Return the current dynamic cross-node state."""

        try:
            state = json.loads(
                self.runtime_state_path.read_text(encoding="utf-8")
            )
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise WorkspaceError(f"Cannot load runtime state: {error}") from error
        if not isinstance(state, dict):
            raise WorkspaceError("Runtime state must be a JSON object")
        return state

    def update_runtime_state(self, updates: dict[str, Any]) -> None:
        """Merge validated dynamic values into cross-node state."""

        if not updates:
            return
        state = self.runtime_state()
        state.update(updates)
        atomic_write_json(self.runtime_state_path, state)

    @property
    def history_path(self) -> Path:
        """Return the executor-owned node history path."""

        return self.root / self.HISTORY_FILENAME

    @property
    def model_calls_path(self) -> Path:
        """Return the optional detailed model-call trace path."""

        return self.root / self.MODEL_CALLS_FILENAME

    def append_model_calls(
        self,
        node_id: str,
        attempt: int,
        calls: list[ModelCall],
    ) -> None:
        """Append detailed model-call diagnostics."""

        if not calls:
            return
        records = [
            {
                "node_id": node_id,
                "attempt": attempt,
                **asdict(call),
            }
            for call in calls
        ]
        atomic_append_jsonl(self.model_calls_path, records)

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

        if offset < 0:
            raise WorkspaceError("offset must not be negative")
        if limit < 1 or limit > MAX_RESOURCE_READ_BYTES:
            raise WorkspaceError(
                f"limit must be between 1 and {MAX_RESOURCE_READ_BYTES} bytes"
            )
        path = _bounded_workspace_path(
            self.resources_directory,
            relative_path,
        )
        with path.open("rb") as stream:
            stream.seek(offset)
            return stream.read(limit)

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
        runtime_state_path = workspace_root / cls.RUNTIME_STATE_FILENAME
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
            executor_prompt_path.write_text(
                files("executor")
                .joinpath("guidance", "executor.md")
                .read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            atomic_write_json(runtime_state_path, {})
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
            history = HistorySession.initialize(
                history_path,
                execution_id=execution_id,
                graph=graph,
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

        return cls(
            execution_id=execution_id,
            root=workspace_root,
            graph=graph,
            history=history,
            skills=skills,
            request_documents=request_documents,
            request_record=request.metadata(),
        )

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
        required_paths = [
            workspace_root
            / cls.AGENTS_DIRECTORY_NAME
            / cls.EXECUTOR_PROMPT_FILENAME,
            workspace_root / cls.AUDIT_DIRECTORY_NAME,
            workspace_root / cls.RUNTIME_STATE_FILENAME,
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
            skills=skills,
            request_documents=request_documents,
            request_record=request_record,
        )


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
