"""Serve the local executor visualization and its JSON API."""

import argparse
import base64
import binascii
import hashlib
import json
import mimetypes
import re
import sys
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import boto3
from dotenv import load_dotenv
from langgraph.checkpoint.memory import InMemorySaver

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from provider import ModelHandle, ModelMetadata, ModelRole, ModelSelection, ModelSpec, ProviderConfigurationError
from provider.aws_service.bedrock import create_bedrock_client, create_bedrock_model
from provider.aws_service.settings import DEFAULT_ENV_FILE, load_aws_settings
from provider.config import ProviderConfig, load_provider_config
from provider.contracts import thaw_json_value
from executor.node import NodeExecutor
from executor.graph import PolicyGraph
from executor.hook import HookExecutor
from executor.runtime import ExecutionCoordinator
from executor.request import RequestDocument, RunRequest
from executor.workspace import ExecutionWorkspace
from executor.validation import canonical_graph_hash, validate_graph

STATIC_ROOT = Path(__file__).resolve().parent / "frontend" / "dist"
GRAPH_SEARCH_ROOTS: tuple[Path, ...] = (
    PROJECT_ROOT / "graph",
    PROJECT_ROOT / "benchmark" / "graph",
)
DEFAULT_GRAPH_PACKAGE = "graph/dlmlfraud_124_paystub_block_reg"
MAX_REQUEST_BYTES = 2_000_000
MAX_DOCUMENT_REQUEST_BYTES = 18_000_000
MAX_DOCUMENT_BYTES = 12_000_000
MAX_DOCUMENTS = 10
SAFE_AGENT_ROLE = re.compile(r"^[a-z][a-z0-9_-]*$")


class APIError(ValueError):
    """An expected client error with an HTTP status."""

    def __init__(self, message: str, status: HTTPStatus) -> None:
        super().__init__(message)
        self.status = status


class _RequestModels:
    """Resolve the agent/hook selections to Bedrock models built with this request's credentials."""

    def __init__(self, models: dict[ModelSelection, tuple[Any, ModelSpec]], role_defaults: dict[ModelRole, ModelSelection]) -> None:
        self._models = models
        self._role_defaults = role_defaults

    def default(self, role: ModelRole) -> ModelSelection:
        return self._role_defaults[role]

    def select(self, role: ModelRole, model: str, alias: str | None = None) -> ModelSelection:
        return ModelSelection(model, alias or self._role_defaults[role].alias)

    def resolve(self, selection: ModelSelection, *, scope: str) -> ModelHandle:
        try:
            model, spec = self._models[selection]
        except KeyError as error:
            raise ProviderConfigurationError(
                f"The visualization runs only its agent and hook models, not {selection.model!r}."
            ) from error
        return ModelHandle(
            model,
            ModelMetadata(
                alias=selection.alias, model_id=spec.model_id, provider="bedrock",
                parameters=spec.parameters, region=None,
            ),
        )


@dataclass(frozen=True, slots=True, repr=False)
class BedrockCredentials:
    """Temporary credentials accepted by the local visualization only."""

    access_key_id: str = ""
    secret_access_key: str = ""
    session_token: str = ""

    @classmethod
    def from_payload(cls, payload: Any) -> "BedrockCredentials":
        if payload is None:
            return cls()
        if not isinstance(payload, dict):
            raise APIError(
                "The credentials field must be an object.",
                HTTPStatus.BAD_REQUEST,
            )
        values: dict[str, str] = {}
        for key in ("access_key_id", "secret_access_key", "session_token"):
            value = payload.get(key, "")
            if not isinstance(value, str):
                raise APIError(
                    f"Credential field '{key}' must be a string.",
                    HTTPStatus.BAD_REQUEST,
                )
            values[key] = value.strip()
        if bool(values["access_key_id"]) != bool(values["secret_access_key"]):
            raise APIError(
                "Access key ID and secret access key must be provided together.",
                HTTPStatus.BAD_REQUEST,
            )
        if values["session_token"] and not values["access_key_id"]:
            raise APIError(
                "A session token requires an access key ID and secret access key.",
                HTTPStatus.BAD_REQUEST,
            )
        return cls(**values)

    def create_session(self) -> Any:
        """Create a boto3 session without retaining credential values."""

        if not self.access_key_id:
            load_dotenv(DEFAULT_ENV_FILE, override=False)
            return boto3.Session()
        arguments = {
            "aws_access_key_id": self.access_key_id,
            "aws_secret_access_key": self.secret_access_key,
        }
        if self.session_token:
            arguments["aws_session_token"] = self.session_token
        return boto3.Session(**arguments)


def _configured_agent_models() -> dict[str, str]:
    """Return each configured role's default model ID."""

    return {
        role: selection.model
        for role, selection in load_provider_config().role_defaults.items()
    }


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _decode_request_documents(
    payload: Any,
) -> list[RequestDocument]:
    if payload is None:
        return []
    if not isinstance(payload, list):
        raise APIError(
            "Run request documents must be a list.",
            HTTPStatus.BAD_REQUEST,
        )
    if len(payload) > MAX_DOCUMENTS:
        raise APIError(
            f"A request may include at most {MAX_DOCUMENTS} documents.",
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        )

    documents: list[RequestDocument] = []
    total_bytes = 0
    for entry in payload:
        if not isinstance(entry, dict):
            raise APIError(
                "Each request document must be an object.",
                HTTPStatus.BAD_REQUEST,
            )
        name = entry.get("name")
        media_type = entry.get("media_type")
        content_text = entry.get("content_base64")
        if not isinstance(name, str):
            raise APIError(
                "A request document filename is invalid.",
                HTTPStatus.BAD_REQUEST,
            )
        if not isinstance(content_text, str):
            raise APIError(
                "Request document content must be base64 text.",
                HTTPStatus.BAD_REQUEST,
            )
        try:
            content = base64.b64decode(content_text, validate=True)
        except (binascii.Error, ValueError) as error:
            raise APIError(
                "Request document content is not valid base64.",
                HTTPStatus.BAD_REQUEST,
            ) from error
        total_bytes += len(content)
        if total_bytes > MAX_DOCUMENT_BYTES:
            raise APIError(
                "Request documents are too large.",
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )
        if not isinstance(media_type, str) or not media_type:
            media_type = mimetypes.guess_type(name)[0]
        try:
            documents.append(
                RequestDocument(
                    name=name,
                    media_type=media_type or "application/octet-stream",
                    value=content,
                )
            )
        except ValueError as error:
            raise APIError(str(error), HTTPStatus.BAD_REQUEST) from error
    return documents


def _document_summaries(
    documents: list[RequestDocument],
) -> list[dict[str, Any]]:
    return [document.metadata() for document in documents]


def _decode_run_request(payload: Any) -> RunRequest:
    if not isinstance(payload, dict):
        raise APIError(
            "The request field must be an object.",
            HTTPStatus.BAD_REQUEST,
        )
    text = payload.get("text", "")
    retained = payload.get("copy_user_docs")
    if not isinstance(text, str):
        raise APIError("Request text must be a string.", HTTPStatus.BAD_REQUEST)
    if not isinstance(retained, bool):
        raise APIError(
            "copy_user_docs must be a boolean.",
            HTTPStatus.BAD_REQUEST,
        )
    if retained:
        raise APIError(
            "The visualization currently supports ephemeral request "
            "documents only.",
            HTTPStatus.BAD_REQUEST,
        )
    documents = _decode_request_documents(payload.get("documents"))
    try:
        return RunRequest(
            text=text,
            documents=tuple(documents),
            copy_user_docs=retained,
        )
    except ValueError as error:
        raise APIError(str(error), HTTPStatus.BAD_REQUEST) from error


@dataclass(slots=True)
class ExecutionRecord:
    """Mutable state for the one execution displayed by the console."""

    execution_id: str
    package_path: Path
    graph_document: dict[str, Any]
    mode: str
    agent_model_id: str | None
    hook_model_id: str | None
    record_model_calls: bool = False
    status: str = "starting"
    started_at: str = field(default_factory=_utc_now)
    completed_at: str | None = None
    current_node_id: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    request_documents: list[RequestDocument] = field(default_factory=list)
    copy_user_docs: bool = False
    error: str | None = None
    workspace: ExecutionWorkspace | None = None
    coordinator: ExecutionCoordinator | None = None
    thread: threading.Thread | None = None


def _aggregate_usage(
    history: list[dict[str, Any]],
    current_usage: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    usages = [
        usage
        for entry in history
        if isinstance((usage := entry.get("usage")), dict)
    ]
    if current_usage is not None:
        usages.append(current_usage)
    if not usages:
        return None

    totals = {
        field: sum(int(usage.get(field, 0)) for usage in usages)
        for field in (
            "model_call_count",
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "model_latency_ms",
        )
        if any(field in usage for usage in usages)
    }
    tool_call_counts: dict[str, int] = {}
    for usage in usages:
        for name, count in usage.get("tool_call_counts", {}).items():
            tool_call_counts[name] = tool_call_counts.get(name, 0) + int(count)
    totals["tool_call_counts"] = tool_call_counts
    return totals


def _write_request_record(record: ExecutionRecord) -> None:
    if record.workspace is None:
        return
    document = dict(record.workspace.request_record)
    document["copy_user_docs"] = record.copy_user_docs
    document["messages"] = [
        {
            "text": message["content"],
            "documents": message.get("documents", []),
        }
        for message in record.messages
    ]
    document["documents"] = [
        source.metadata(retained=record.copy_user_docs)
        for source in record.request_documents
    ]
    record.workspace.request_record = document
    record.workspace.request_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


class VisualizationState:
    """Coordinate validated packages, executor runs, and UI state."""

    def __init__(
        self,
        *,
        simulation_delay: float = 0.55,
    ) -> None:
        self.simulation_delay = simulation_delay
        self.lock = threading.RLock()
        self.current: ExecutionRecord | None = None

    def bootstrap(self) -> dict[str, Any]:
        """Return sanitized configuration required for first render."""

        aws_settings = load_aws_settings()
        agents = {
            role: {"model": model_id, "reasoning": None}
            for role, model_id in _configured_agent_models().items()
        }
        packages = self.list_packages()
        return {
            "packages": packages,
            "registrations": self.list_registrations(),
            "aws": {
                **aws_settings.sanitized_diagnostics(),
                "status": "not_tested",
            },
            "provider": "aws",
            "agents": agents,
            "providerAgents": {"aws": agents},
        }

    def list_packages(self) -> list[dict[str, Any]]:
        """Find valid graph packages below the standard graph root."""

        packages: list[dict[str, Any]] = []
        seen: set[Path] = set()
        for search_root in GRAPH_SEARCH_ROOTS:
            if not search_root.is_dir():
                continue
            for graph_path in sorted(search_root.rglob("graph.json")):
                package_root = graph_path.parent
                if package_root in seen:
                    continue
                seen.add(package_root)
                try:
                    graph = self._load_graph_document(package_root)
                except (OSError, TypeError, ValueError):
                    continue
                packages.append(
                    {
                        "path": package_root.relative_to(PROJECT_ROOT).as_posix(),
                        "graph_id": graph["graph_metadata"]["graph_id"],
                        "policy_id": graph["graph_metadata"]["policy_id"],
                        "version": graph["graph_metadata"]["graph_version"],
                        "review_only": not (package_root / "memory.md").is_file(),
                    }
                )
        return sorted(
            packages,
            key=lambda package: (
                package["path"] != DEFAULT_GRAPH_PACKAGE,
                not package["review_only"],
                package["path"],
            ),
        )

    def list_registrations(self) -> list[dict[str, Any]]:
        """Find block registries below the standard graph root."""

        registrations: list[dict[str, Any]] = []
        seen: set[Path] = set()
        for search_root in GRAPH_SEARCH_ROOTS:
            if not search_root.is_dir():
                continue
            for registry_path in sorted(search_root.rglob("block-registry.json")):
                package_root = registry_path.parent
                if package_root in seen:
                    continue
                seen.add(package_root)
                try:
                    registry = json.loads(registry_path.read_text(encoding="utf-8"))
                    policy = registry["policy"]
                    blocks = registry["blocks"]
                    if not isinstance(policy, dict) or not isinstance(blocks, list):
                        continue
                    registrations.append(
                        {
                            "path": package_root.relative_to(PROJECT_ROOT).as_posix(),
                            "policy_id": str(policy["policy_id"]),
                            "version": str(policy["version"]),
                            "status": str(registry["status"]),
                            "block_count": len(blocks),
                        }
                    )
                except (KeyError, OSError, TypeError, ValueError):
                    continue
        return registrations

    def load_graph(self, package_text: str) -> dict[str, Any]:
        """Load one validated graph and its optional overlay."""

        package_path = self._resolve_package(package_text)
        document = self._load_graph_document(package_path)
        executable = (package_path / "memory.md").is_file()
        graph = PolicyGraph.load(package_path) if executable else None
        document["overlay"] = (
            json.loads(graph.overlay_path.read_text(encoding="utf-8"))
            if graph is not None and graph.overlay_path is not None
            else None
        )
        document["package"] = {
            "path": package_path.relative_to(PROJECT_ROOT).as_posix(),
            "graph_hash": canonical_graph_hash(document),
            "has_overlay": graph.has_overlay if graph is not None else False,
            "review_only": not executable,
            "resources": [
                {
                    "path": path.relative_to(
                        graph.resources_directory
                    ).as_posix(),
                    "size": path.stat().st_size,
                }
                for path in (
                    sorted(graph.resources_directory.rglob("*"))
                    if graph is not None and graph.resources_directory is not None
                    else []
                )
                if path.is_file()
            ],
        }
        return document

    def load_policy(self, package_text: str) -> dict[str, str]:
        """Return the package's original local policy markdown."""

        package_path = self._resolve_package(package_text)
        document = self._load_graph_document(package_path)
        sources = document.get("policy_sources", {})
        if not isinstance(sources, dict) or not sources:
            raise APIError(
                "The graph does not declare a policy source.",
                HTTPStatus.NOT_FOUND,
            )
        source = next(iter(sources.values()))
        if not isinstance(source, dict) or not isinstance(source.get("uri"), str):
            raise APIError(
                "The graph policy source is invalid.",
                HTTPStatus.BAD_REQUEST,
            )
        policy_path = (package_path / source["uri"]).resolve()
        try:
            policy_path.relative_to(package_path)
        except ValueError as error:
            raise APIError(
                "The policy source must be inside its graph package.",
                HTTPStatus.BAD_REQUEST,
            ) from error
        if not policy_path.is_file():
            raise APIError(
                "The original policy markdown was not found.",
                HTTPStatus.NOT_FOUND,
            )
        return {
            "package": package_path.relative_to(PROJECT_ROOT).as_posix(),
            "title": str(source.get("title") or policy_path.stem),
            "source": policy_path.relative_to(PROJECT_ROOT).as_posix(),
            "content": policy_path.read_text(encoding="utf-8"),
        }

    @staticmethod
    def _load_graph_document(package_path: Path) -> dict[str, Any]:
        """Load a graph valid for visualization, with or without execution files."""

        graph_path = package_path / "graph.json"
        try:
            document = json.loads(graph_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"Cannot read graph: {error}") from error
        if not isinstance(document, dict):
            raise ValueError("Graph must be a JSON object.")
        validate_graph(document)
        return document

    def load_registration(self, registration_text: str) -> dict[str, Any]:
        """Return one validated policy block registration for visualization."""

        registration_path = self._resolve_registration(registration_text)
        registry_path = registration_path / "block-registry.json"
        policy_path = registration_path / "policy.md"
        if not registry_path.is_file() or not policy_path.is_file():
            raise APIError(
                "The block registration is incomplete.",
                HTTPStatus.NOT_FOUND,
            )
        try:
            registry = json.loads(registry_path.read_text(encoding="utf-8"))
            blocks = registry["blocks"]
            policy = registry["policy"]
        except (KeyError, OSError, TypeError, ValueError) as error:
            raise APIError(
                "The block registry is invalid.",
                HTTPStatus.BAD_REQUEST,
            ) from error
        if not isinstance(blocks, list) or not isinstance(policy, dict):
            raise APIError("The block registry is invalid.", HTTPStatus.BAD_REQUEST)

        content = policy_path.read_text(encoding="utf-8")
        if not all(isinstance(block, dict) and isinstance(block.get("text"), str) for block in blocks):
            raise APIError("The block registry is invalid.", HTTPStatus.BAD_REQUEST)
        if "".join(block["text"] for block in blocks) != content:
            raise APIError(
                "Registered block text does not reconstruct the policy.",
                HTTPStatus.BAD_REQUEST,
            )
        return {
            "registration": registration_path.relative_to(PROJECT_ROOT).as_posix(),
            "title": str(policy.get("policy_id") or policy_path.stem),
            "source": policy_path.relative_to(PROJECT_ROOT).as_posix(),
            "content": content,
            "status": str(registry.get("status", "needs_review")),
            "review_reasons": registry.get("review_reasons", []),
            "blocks": blocks,
        }

    def load_package_block_registry(self, package_text: str) -> dict[str, Any]:
        """Return the registry whose preserved policy matches a graph package."""

        package_path = self._resolve_package(package_text)
        policy = self.load_policy(package_text)
        policy_hash = f"sha256:{hashlib.sha256(policy['content'].encode('utf-8')).hexdigest()}"
        search_roots = [root.resolve() for root in GRAPH_SEARCH_ROOTS if root.is_dir()]

        # Multiple registries can share one policy hash. Prefer a registry near
        # the selected package before scanning the rest of the graph roots.
        scoped_registry_paths: list[Path] = []
        scoped_seen: set[Path] = set()
        for root in search_roots:
            for directory in [package_path, *package_path.parents]:
                if not (directory == root or root in directory.parents):
                    continue
                candidate = directory / "block-registry.json"
                if candidate in scoped_seen:
                    continue
                scoped_seen.add(candidate)
                scoped_registry_paths.append(candidate)

        remaining_registry_paths: list[Path] = []
        for root in search_roots:
            for path in sorted(root.rglob("block-registry.json")):
                if path in scoped_seen:
                    continue
                remaining_registry_paths.append(path)

        for registry_path in [*scoped_registry_paths, *remaining_registry_paths]:
            try:
                registry = json.loads(registry_path.read_text(encoding="utf-8"))
                registered_policy = registry["policy"]
                blocks = registry["blocks"]
            except (KeyError, OSError, TypeError, ValueError):
                continue
            if (
                isinstance(registered_policy, dict)
                and registered_policy.get("content_hash") == policy_hash
                and isinstance(blocks, list)
            ):
                return {
                    "package": package_path.relative_to(PROJECT_ROOT).as_posix(),
                    "title": policy["title"],
                    "source": policy["source"],
                    "content": policy["content"],
                    "status": str(registry.get("status", "needs_review")),
                    "review_reasons": registry.get("review_reasons", []),
                    "blocks": blocks,
                }
        raise APIError(
            "No block registry matches this graph package's preserved policy.",
            HTTPStatus.NOT_FOUND,
        )

    def start_execution(
        self,
        *,
        package_text: str,
        request_payload: Any,
        mode: str,
        credentials: BedrockCredentials | None = None,
        agents: dict[str, Any] | None = None,
        record_model_calls: Any = False,
    ) -> dict[str, Any]:
        """Start a simulated preview or the real ExecutionCoordinator."""

        if mode not in {"simulate", "live"}:
            raise APIError(
                "Execution mode must be 'simulate' or 'live'.",
                HTTPStatus.BAD_REQUEST,
            )
        if not isinstance(record_model_calls, bool):
            raise APIError(
                "record_model_calls must be a boolean.",
                HTTPStatus.BAD_REQUEST,
            )
        request = _decode_run_request(request_payload)
        with self.lock:
            if self.current is not None and self.current.status in {
                "starting",
                "running",
            }:
                raise APIError(
                    "An execution is already running.",
                    HTTPStatus.CONFLICT,
                )

        package_path = self._resolve_package(package_text)
        graph = PolicyGraph.load(package_path)
        graph_document = self.load_graph(package_text)
        session_agents = self._validate_agent_models(agents)
        workspace = None
        if mode == "live":
            agent_model = session_agents.get("agent")
            if not agent_model or not agent_model.strip():
                raise APIError(
                    "Configure an agent model before a live run.",
                    HTTPStatus.BAD_REQUEST,
                )
            config = load_provider_config()
            agent_choice = self._select_model(config, "agent", agent_model)
            hook_model = session_agents.get("hook")
            # A cleared hook model falls back to the [role_defaults.hook] model.
            hook_choice = self._select_model(
                config,
                "hook",
                hook_model if hook_model and hook_model.strip() else config.role_defaults["hook"].model,
            )
            workspace = ExecutionWorkspace.initialize(
                graph=graph,
                request=request,
                # Browser uploads are in-memory bytes, which only copy_graph_files=True supports.
                copy_graph_files=True,
            )
        execution_id = (
            workspace.execution_id
            if workspace is not None
            else datetime.now(timezone.utc).strftime("exec_%Y%m%d_%H%M%S")
        )
        record = ExecutionRecord(
            execution_id=execution_id,
            package_path=package_path,
            graph_document=graph_document,
            mode=mode,
            agent_model_id=session_agents.get("agent"),
            hook_model_id=session_agents.get("hook"),
            record_model_calls=(
                record_model_calls if mode == "live" else False
            ),
            request_documents=list(request.documents),
            copy_user_docs=False,
            workspace=workspace,
        )
        record.messages.append(
            {
                "role": "user",
                "content": request.text,
                "received_at": _utc_now(),
                "documents": _document_summaries(list(request.documents)),
            }
        )

        if mode == "live":
            _write_request_record(record)
            built: dict[ModelSelection, tuple[Any, ModelSpec]] = {}
            for selection, spec in (agent_choice, hook_choice):
                if selection not in built:
                    built[selection] = (self._build_model(spec, credentials), spec)
            checkpointer = InMemorySaver()
            session = _RequestModels(
                built,
                {"agent": agent_choice[0], "hook": hook_choice[0]},
            )
            executor = NodeExecutor(
                workspace=record.workspace,
                checkpointer=checkpointer,
            )
            hook = HookExecutor(
                workspace=record.workspace,
                checkpointer=checkpointer,
                provider_session=session,
            )
            record.coordinator = ExecutionCoordinator(
                workspace=record.workspace,
                node_executor=executor,
                hook_executor=hook,
                provider_session=session,
            )

        target = (
            self._run_simulation if mode == "simulate" else self._run_live
        )
        record.thread = threading.Thread(
            target=target,
            args=(record,),
            name=f"executor-visualization-{execution_id}",
            daemon=True,
        )
        with self.lock:
            self.current = record
            record.status = "running"
        record.thread.start()
        return self.execution_snapshot()

    def execution_snapshot(self) -> dict[str, Any]:
        """Return a thread-safe, JSON-ready view of the current execution."""

        with self.lock:
            record = self.current
            if record is None:
                return {
                    "execution_id": None,
                    "status": "idle",
                    "current_node_id": None,
                    "current_hook_id": None,
                    "request": None,
                    "history": [],
                    "hook_history": [],
                    "messages": [],
                    "usage": None,
                    "current_usage": None,
                    "record_model_calls": False,
                }
            history = record.history
            hook_history: list[dict[str, Any]] = []
            current_node_id = record.current_node_id
            current_hook_id = None
            current_usage = None
            if record.workspace is not None:
                history = list(record.workspace.history.entries)
                hook_history = list(record.workspace.history.hook_entries)
            if record.coordinator is not None and record.status == "running":
                current_hook_id = record.coordinator.hook.current_hook_id
                current_node_id = (
                    None
                    if current_hook_id is not None
                    else record.coordinator.current_node_id
                )
                current_usage = record.coordinator.current_usage
            return {
                "execution_id": record.execution_id,
                "package": record.package_path.relative_to(
                    PROJECT_ROOT
                ).as_posix(),
                "request": {
                    "copy_user_docs": record.copy_user_docs,
                    "documents": _document_summaries(
                        record.request_documents
                    ),
                },
                "mode": record.mode,
                "record_model_calls": record.record_model_calls,
                "status": record.status,
                "started_at": record.started_at,
                "completed_at": record.completed_at,
                "current_node_id": current_node_id,
                "current_hook_id": current_hook_id,
                "history": list(history),
                "hook_history": hook_history,
                "usage": _aggregate_usage(
                    [*history, *hook_history],
                    current_usage,
                ),
                "current_usage": current_usage,
                "messages": list(record.messages),
                "error": record.error,
                "workspace": (
                    str(record.workspace.root)
                    if record.workspace is not None
                    else None
                ),
            }

    def add_message(
        self,
        content: str,
        documents: Any = None,
    ) -> dict[str, Any]:
        """Persist operator input for later node attempts and display it."""

        if not isinstance(content, str):
            raise APIError("Message must be text.", HTTPStatus.BAD_REQUEST)
        content = content.strip()
        with self.lock:
            if self.current is None:
                raise APIError(
                    "Start an execution before sending operator input.",
                    HTTPStatus.CONFLICT,
                )
            decoded_documents = _decode_request_documents(documents)
            if not content and not decoded_documents:
                raise APIError(
                    "Message cannot be empty.",
                    HTTPStatus.BAD_REQUEST,
                )
            message = {
                "role": "user",
                "content": content,
                "received_at": _utc_now(),
                "documents": _document_summaries(decoded_documents),
            }
            self.current.messages.append(message)
            self.current.request_documents.extend(decoded_documents)
            if self.current.workspace is not None:
                self.current.workspace.request_documents = tuple(
                    self.current.request_documents
                )
            _write_request_record(self.current)
        return self.execution_snapshot()

    def test_bedrock(
        self,
        credentials: BedrockCredentials | None = None,
    ) -> dict[str, Any]:
        """Run a non-inference Bedrock control-plane request and list models."""

        settings = load_aws_settings()
        session = (credentials or BedrockCredentials()).create_session()
        client_arguments: dict[str, object] = {}
        if settings.effective_region:
            client_arguments["region_name"] = settings.effective_region
        if settings.aws_ca_bundle:
            client_arguments["verify"] = str(settings.aws_ca_bundle)
        try:
            control_client = session.client("bedrock", **client_arguments)
            response = control_client.list_foundation_models(
                byOutputModality="TEXT"
            )
        except Exception as error:
            return {
                "status": "failed",
                "provider": "aws",
                "aws": settings.sanitized_diagnostics(),
                "models": [],
                "error": (
                    "Bedrock model discovery failed "
                    f"({type(error).__name__}). Check credentials, region, "
                    "network access, and Bedrock permissions."
                ),
            }

        models = []
        for summary in response.get("modelSummaries", []):
            if "TEXT" not in summary.get("inputModalities", []):
                continue
            models.append(
                {
                    "id": summary.get("modelId"),
                    "name": summary.get("modelName"),
                    "provider": summary.get("providerName"),
                    "streaming": summary.get(
                        "responseStreamingSupported", False
                    ),
                    "reasoning_efforts": [],
                }
            )
        models.sort(
            key=lambda model: (
                model["provider"] or "",
                model["name"] or "",
            )
        )
        return {
            "status": "ready",
            "provider": "aws",
            "aws": settings.sanitized_diagnostics(),
            "models": models,
            "error": None,
        }

    def _validate_agent_models(
        self,
        agents: dict[str, Any] | None,
    ) -> dict[str, str | None]:
        """Validate session model selections without persisting them."""

        configured = _configured_agent_models()
        if agents is None:
            return configured
        if not isinstance(agents, dict):
            raise APIError(
                "The agents field must be an object.",
                HTTPStatus.BAD_REQUEST,
            )
        if not set(agents).issubset(configured):
            raise APIError(
                "Model settings contain an unknown agent role.",
                HTTPStatus.BAD_REQUEST,
            )
        normalized = dict(configured)
        for role, model_id in agents.items():
            if not SAFE_AGENT_ROLE.fullmatch(role):
                raise APIError("Agent role is invalid.", HTTPStatus.BAD_REQUEST)
            if model_id is None:
                normalized[role] = None
                continue
            if not isinstance(model_id, str) or not model_id.strip():
                raise APIError(
                    f"Model for agent '{role}' must be a non-empty string.",
                    HTTPStatus.BAD_REQUEST,
                )
            normalized[role] = model_id.strip()
        return normalized

    def _build_model(
        self,
        spec: ModelSpec,
        credentials: BedrockCredentials | None,
    ) -> Any:
        aws_credentials = credentials or BedrockCredentials()
        client = create_bedrock_client(
            load_aws_settings(),
            session=aws_credentials.create_session(),
        )
        return create_bedrock_model(
            model_id=spec.model_id,
            client=client,
            model_kwargs={name: thaw_json_value(value) for name, value in spec.parameters.items()},
        )

    @staticmethod
    def _select_model(config: ProviderConfig, role: ModelRole, model_id: str) -> tuple[ModelSelection, ModelSpec]:
        """Select a model for a role with that role's default alias and resolve its configured parameters."""

        try:
            selection = config.select(role, model_id)
            spec = config.resolve(selection)
        except ProviderConfigurationError as error:
            raise APIError(
                f"The {role} model cannot run: {error}", HTTPStatus.BAD_REQUEST,
            ) from error
        if spec.provider != "bedrock":
            raise APIError(
                f"The {role} model {model_id!r} is not a Bedrock model.", HTTPStatus.BAD_REQUEST,
            )
        return selection, spec

    def _resolve_package(self, package_text: str) -> Path:
        if not isinstance(package_text, str) or not package_text.strip():
            raise APIError("Select a graph package.", HTTPStatus.BAD_REQUEST)
        candidate = (PROJECT_ROOT / package_text).resolve()
        if not any(
            self._is_within(candidate, root) for root in GRAPH_SEARCH_ROOTS
        ):
            raise APIError(
                "Graph packages must be inside a configured graph directory.",
                HTTPStatus.BAD_REQUEST,
            )
        if not candidate.is_dir():
            raise APIError(
                "The selected graph package does not exist.",
                HTTPStatus.NOT_FOUND,
            )
        return candidate

    @staticmethod
    def _is_within(candidate: Path, root: Path) -> bool:
        try:
            candidate.relative_to(root.resolve())
        except ValueError:
            return False
        return True

    def _resolve_registration(self, registration_text: str) -> Path:
        if not isinstance(registration_text, str) or not registration_text.strip():
            raise APIError("Select a block registration.", HTTPStatus.BAD_REQUEST)
        candidate = (PROJECT_ROOT / registration_text).resolve()
        if not any(
            self._is_within(candidate, root) for root in GRAPH_SEARCH_ROOTS
        ):
            raise APIError(
                "Block registrations must be inside a configured graph directory.",
                HTTPStatus.BAD_REQUEST,
            )
        if not candidate.is_dir():
            raise APIError(
                "The selected block registration does not exist.",
                HTTPStatus.NOT_FOUND,
            )
        return candidate

    def _run_live(self, record: ExecutionRecord) -> None:
        coordinator = record.coordinator
        try:
            if coordinator is None:
                raise RuntimeError("Execution coordinator was not initialized.")
            status = coordinator.run()
            with self.lock:
                record.status = status
                record.current_node_id = None
                record.completed_at = _utc_now()
        except Exception as error:
            with self.lock:
                record.status = "failed"
                record.error = (
                    f"Executor failed ({type(error).__name__}): {error}"
                )
                record.current_node_id = None
                record.completed_at = _utc_now()
        finally:
            if coordinator is not None:
                provider_models = [
                    getattr(getattr(coordinator, role, None), "model", None)
                    for role in ("executor", "hook")
                ]
                models = {
                    id(model): model
                    for model in provider_models
                    if model is not None
                }
                for model in models.values():
                    close = getattr(model, "close", None)
                    if callable(close):
                        close()
            with self.lock:
                record.coordinator = None

    def _run_simulation(self, record: ExecutionRecord) -> None:
        try:
            document = record.graph_document
            nodes = document["nodes"]
            configured_model = record.agent_model_id
            for entry_id in document["entry_nodes"]:
                node_id: str | None = entry_id
                visited: set[str] = set()
                while node_id is not None:
                    if node_id in visited:
                        raise RuntimeError(
                            f"Simulation encountered a cycle at {node_id}."
                        )
                    visited.add(node_id)
                    node = nodes[node_id]
                    started_at = _utc_now()
                    with self.lock:
                        record.current_node_id = node_id
                    time.sleep(self.simulation_delay)
                    next_nodes, outcome = _preview_route(node)
                    completed_at = _utc_now()
                    result: dict[str, Any] = {}
                    if outcome is not None:
                        result["decision"] = outcome
                    with self.lock:
                        record.history.append(
                            {
                                "node_id": node_id,
                                "attempt": 1,
                                "category": node["category"],
                                "status": "completed",
                                "started_at": started_at,
                                "completed_at": completed_at,
                                "result": result,
                                "next_nodes": next_nodes,
                                "agent_record": {
                                    "provider": "aws",
                                    "model_id": configured_model or "not-configured",
                                },
                                "usage": None,
                                "errors": [],
                            }
                        )
                    node_id = next_nodes[0] if next_nodes else None
            with self.lock:
                record.current_node_id = None
                record.status = "completed"
                record.completed_at = _utc_now()
        except Exception as error:
            with self.lock:
                record.current_node_id = None
                record.status = "failed"
                record.error = f"Simulation failed: {error}"
                record.completed_at = _utc_now()


def _preview_route(node: dict[str, Any]) -> tuple[list[str], str | None]:
    if node["category"] != "decide":
        return list(node.get("next", [])), None
    outcome, branch = next(iter(node["branches"].items()))
    return list(branch["next"]), outcome


class VisualizationHandler(BaseHTTPRequestHandler):
    """HTTP handler for static assets and the local JSON API."""

    state: VisualizationState

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        try:
            if path == "/api/bootstrap":
                self._send_json(self.state.bootstrap())
            elif path == "/api/executions/current":
                self._send_json(self.state.execution_snapshot())
            elif not path.startswith("/api/"):
                self._send_static(path)
            else:
                self._send_error("Route not found.", HTTPStatus.NOT_FOUND)
        except APIError as error:
            self._send_error(str(error), error.status)
        except Exception as error:
            self._send_error(
                f"Server error ({type(error).__name__}).",
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def do_POST(self) -> None:
        path = urlsplit(self.path).path
        try:
            request_limit = (
                MAX_DOCUMENT_REQUEST_BYTES
                if path in {"/api/executions", "/api/messages"}
                else MAX_REQUEST_BYTES
            )
            payload = self._read_json(request_limit)
            if path == "/api/graph":
                self._send_json(self.state.load_graph(payload.get("package", "")))
            elif path == "/api/policy":
                self._send_json(self.state.load_policy(payload.get("package", "")))
            elif path == "/api/registration":
                if "package" in payload:
                    self._send_json(
                        self.state.load_package_block_registry(payload.get("package", ""))
                    )
                else:
                    self._send_json(
                        self.state.load_registration(payload.get("registration", ""))
                    )
            elif path == "/api/executions":
                result = self.state.start_execution(
                    package_text=payload.get("package", ""),
                    request_payload=payload.get("request"),
                    mode=payload.get("mode", "simulate"),
                    credentials=BedrockCredentials.from_payload(
                        payload.get("credentials")
                    ),
                    agents=payload.get("agents"),
                    record_model_calls=payload.get(
                        "record_model_calls", False
                    ),
                )
                self._send_json(result, HTTPStatus.ACCEPTED)
            elif path == "/api/messages":
                self._send_json(
                    self.state.add_message(
                        payload.get("content", ""),
                        payload.get("documents"),
                    ),
                    HTTPStatus.CREATED,
                )
            elif path == "/api/aws/check":
                self._send_json(self.state.test_bedrock(
                    BedrockCredentials.from_payload(payload.get("credentials"))
                ))
            else:
                self._send_error("Route not found.", HTTPStatus.NOT_FOUND)
        except APIError as error:
            self._send_error(str(error), error.status)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._send_error("Request body must be valid JSON.", HTTPStatus.BAD_REQUEST)
        except Exception as error:
            self._send_error(
                f"Server error ({type(error).__name__}).",
                HTTPStatus.INTERNAL_SERVER_ERROR,
            )

    def _read_json(self, max_bytes: int = MAX_REQUEST_BYTES) -> dict[str, Any]:
        length_text = self.headers.get("Content-Length", "0")
        try:
            length = int(length_text)
        except ValueError as error:
            raise APIError(
                "Content-Length must be an integer.",
                HTTPStatus.BAD_REQUEST,
            ) from error
        if length <= 0 or length > max_bytes:
            raise APIError(
                "Request body is empty or too large.",
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise APIError(
                "Request body must be a JSON object.",
                HTTPStatus.BAD_REQUEST,
            )
        return payload

    def _send_static(self, request_path: str) -> None:
        relative_path = unquote(request_path).lstrip("/") or "index.html"
        candidate = (STATIC_ROOT / relative_path).resolve()
        try:
            candidate.relative_to(STATIC_ROOT)
        except ValueError as error:
            raise APIError("Static path is invalid.", HTTPStatus.BAD_REQUEST) from error
        if not candidate.is_file():
            raise APIError(
                "Packaged frontend asset not found in visualization/frontend/dist.",
                HTTPStatus.NOT_FOUND,
            )
        content_type = mimetypes.guess_type(candidate.name)[0] or (
            "application/octet-stream"
        )
        if content_type.startswith("text/") or content_type in {
            "application/javascript",
            "application/json",
        }:
            content_type += "; charset=utf-8"
        content = candidate.read_bytes()
        self.send_response(HTTPStatus.OK)
        self._security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _send_json(
        self,
        document: dict[str, Any] | list[Any],
        status: HTTPStatus = HTTPStatus.OK,
    ) -> None:
        content = json.dumps(document, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._security_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def _send_error(self, message: str, status: HTTPStatus) -> None:
        self._send_json({"error": message}, status)

    def _security_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; img-src 'self' data:; font-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'",
        )

    def log_message(self, format_text: str, *arguments: Any) -> None:
        message = format_text % arguments
        if '"GET /api/executions/current ' in message:
            return
        print(f"[{self.log_date_time_string()}] {message}")


def create_server(
    host: str,
    port: int,
    *,
    state: VisualizationState | None = None,
) -> ThreadingHTTPServer:
    """Create a configured local visualization server."""

    handler = type(
        "ConfiguredVisualizationHandler",
        (VisualizationHandler,),
        {"state": state or VisualizationState()},
    )
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    arguments = parser.parse_args()
    server = create_server(
        arguments.host,
        arguments.port,
        state=VisualizationState(),
    )
    print(f"Executor visualization: http://{arguments.host}:{arguments.port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
