"""Serve the local executor visualization and its JSON API."""

import argparse
import base64
import binascii
import json
import mimetypes
import os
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
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

import boto3
from dotenv import load_dotenv
from langchain_aws import ChatBedrockConverse
from langchain_openrouter import ChatOpenRouter
from langgraph.checkpoint.memory import InMemorySaver
from openai_codex import Codex

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from aws_provider.bedrock import create_bedrock_client
from aws_provider.settings import DEFAULT_ENV_FILE, load_aws_settings
from codex_provider import CodexAppServerChatModel
from executor.agent.deepagent import NodeExecutor
from executor.graph import PolicyGraph
from executor.hooks import HookExecutor
from executor.settings import (
    REASONING_EFFORTS,
    SUPPORTED_MODEL_PROVIDERS,
    ModelProvider,
    load_agent_model_settings,
)
from executor.runtime import ExecutionCoordinator
from executor.request import RequestDocument, RunRequest
from executor.workspace import ExecutionWorkspace

STATIC_ROOT = Path(__file__).resolve().parent / "frontend" / "dist"
GRAPH_SEARCH_ROOT = PROJECT_ROOT / "graph"
MAX_REQUEST_BYTES = 2_000_000
MAX_DOCUMENT_REQUEST_BYTES = 18_000_000
MAX_DOCUMENT_BYTES = 12_000_000
MAX_DOCUMENTS = 10
SAFE_AGENT_ROLE = re.compile(r"^[a-z][a-z0-9_-]*$")
OPENROUTER_KEY_URL = "https://openrouter.ai/api/v1/key"
OPENROUTER_MODELS_URL = "https://openrouter.ai/api/v1/models"
MAX_PROVIDER_RESPONSE_BYTES = 8_000_000
REASONING_EFFORT_ORDER = (
    "none",
    "minimal",
    "low",
    "medium",
    "high",
    "xhigh",
    "max",
)


class APIError(ValueError):
    """An expected client error with an HTTP status."""

    def __init__(self, message: str, status: HTTPStatus) -> None:
        super().__init__(message)
        self.status = status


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


def _openrouter_api_key(payload: Any) -> str | None:
    """Return a session API key without retaining or logging it."""

    if payload is None:
        return None
    if not isinstance(payload, dict):
        raise APIError(
            "The credentials field must be an object.",
            HTTPStatus.BAD_REQUEST,
        )
    value = payload.get("api_key", "")
    if not isinstance(value, str):
        raise APIError("OpenRouter API key must be a string.", HTTPStatus.BAD_REQUEST)
    return value.strip() or None


def _openrouter_models(document: Any) -> list[dict[str, Any]]:
    """Normalize the authenticated OpenRouter model catalog."""

    if not isinstance(document, dict) or not isinstance(document.get("data"), list):
        raise ValueError("OpenRouter returned an invalid model catalog.")
    models: list[dict[str, Any]] = []
    for entry in document["data"]:
        if not isinstance(entry, dict):
            continue
        model_id = entry.get("id")
        name = entry.get("name")
        if not isinstance(model_id, str) or not model_id.strip():
            continue
        if not isinstance(name, str) or not name.strip():
            name = model_id
        reasoning = entry.get("reasoning")
        efforts: list[str] = []
        if isinstance(reasoning, dict):
            supported = reasoning.get("supported_efforts")
            if supported is None:
                efforts = list(REASONING_EFFORT_ORDER)
            elif isinstance(supported, list):
                efforts = [
                    effort
                    for effort in REASONING_EFFORT_ORDER
                    if effort in supported
                ]
            if reasoning.get("mandatory") is True:
                efforts = [effort for effort in efforts if effort != "none"]
        models.append(
            {
                "id": model_id.strip(),
                "name": name.strip(),
                "provider": model_id.split("/", 1)[0],
                "streaming": True,
                "reasoning_efforts": efforts,
            }
        )
    models.sort(key=lambda model: (model["provider"], model["name"]))
    return models


def _openrouter_json(url: str, api_key: str) -> Any:
    """Load one bounded JSON response from OpenRouter."""

    request = Request(
        url,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json",
            "User-Agent": "AgentFlow-visualization/0.1",
        },
    )
    with urlopen(request, timeout=15) as response:
        content = response.read(MAX_PROVIDER_RESPONSE_BYTES + 1)
    if len(content) > MAX_PROVIDER_RESPONSE_BYTES:
        raise ValueError("OpenRouter response is too large.")
    return json.loads(content.decode("utf-8"))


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
    retained = payload.get("retain_documents")
    if not isinstance(text, str):
        raise APIError("Request text must be a string.", HTTPStatus.BAD_REQUEST)
    if not isinstance(retained, bool):
        raise APIError(
            "retain_documents must be a boolean.",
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
            retain_documents=retained,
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
    provider: ModelProvider
    executor_model_id: str | None
    hook_model_id: str | None
    reasoning: dict[str, str | None] = field(default_factory=dict)
    record_model_calls: bool = False
    status: str = "starting"
    started_at: str = field(default_factory=_utc_now)
    completed_at: str | None = None
    current_node_id: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    request_documents: list[RequestDocument] = field(default_factory=list)
    retain_documents: bool = False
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
    document["messages"] = [
        {
            "text": message["content"],
            "documents": message.get("documents", []),
        }
        for message in record.messages
    ]
    document["documents"] = [
        source.metadata(retained=record.retain_documents)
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
        model_settings = load_agent_model_settings()
        packages = self.list_packages()
        provider_agents = {
            provider: {
                role: {
                    "model": agent.model_for(provider) or "",
                    "reasoning": agent.reasoning_for(provider),
                }
                for role, agent in model_settings.agents.items()
            }
            for provider in sorted(SUPPORTED_MODEL_PROVIDERS)
        }
        return {
            "packages": packages,
            "aws": {
                **aws_settings.sanitized_diagnostics(),
                "status": "not_tested",
            },
            "provider": model_settings.provider,
            "agents": provider_agents[model_settings.provider],
            "providerAgents": provider_agents,
        }

    def list_packages(self) -> list[dict[str, Any]]:
        """Find valid graph packages below the standard graph root."""

        packages: list[dict[str, Any]] = []
        if not GRAPH_SEARCH_ROOT.is_dir():
            return packages
        for graph_path in sorted(GRAPH_SEARCH_ROOT.rglob("graph.json")):
            package_root = graph_path.parent
            if not (package_root / "memory.md").is_file():
                continue
            try:
                graph = PolicyGraph.load(package_root)
            except (OSError, TypeError, ValueError):
                continue
            packages.append(
                {
                    "path": package_root.relative_to(PROJECT_ROOT).as_posix(),
                    "graph_id": graph.graph_id,
                    "policy_id": graph.policy_id,
                    "version": graph.graph_version,
                }
            )
        return packages

    def load_graph(self, package_text: str) -> dict[str, Any]:
        """Load one validated graph and its optional overlay."""

        package_path = self._resolve_package(package_text)
        graph = PolicyGraph.load(package_path)
        document = json.loads(graph.graph_path.read_text(encoding="utf-8"))
        document["overlay"] = (
            json.loads(graph.overlay_path.read_text(encoding="utf-8"))
            if graph.overlay_path is not None
            else None
        )
        document["package"] = {
            "path": package_path.relative_to(PROJECT_ROOT).as_posix(),
            "graph_hash": graph.graph_hash,
            "has_overlay": graph.has_overlay,
            "resources": [
                {
                    "path": path.relative_to(
                        graph.resources_directory
                    ).as_posix(),
                    "size": path.stat().st_size,
                }
                for path in (
                    sorted(graph.resources_directory.rglob("*"))
                    if graph.resources_directory is not None
                    else []
                )
                if path.is_file()
            ],
        }
        return document

    def load_policy(self, package_text: str) -> dict[str, str]:
        """Return the package's original local policy markdown."""

        package_path = self._resolve_package(package_text)
        graph = PolicyGraph.load(package_path)
        document = json.loads(graph.graph_path.read_text(encoding="utf-8"))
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

    def start_execution(
        self,
        *,
        package_text: str,
        request_payload: Any,
        mode: str,
        provider: str = "aws",
        credentials: Any = None,
        agents: dict[str, Any] | None = None,
        reasoning: dict[str, Any] | None = None,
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
        if provider not in SUPPORTED_MODEL_PROVIDERS:
            raise APIError(
                f"Provider must be one of {sorted(SUPPORTED_MODEL_PROVIDERS)}.",
                HTTPStatus.BAD_REQUEST,
            )
        selected_provider = provider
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
        session_agents = self._validate_agent_models(agents, selected_provider)
        session_reasoning = self._validate_reasoning(reasoning, selected_provider)
        workspace = None
        if mode == "live":
            executor_model = session_agents.get("executor")
            if not executor_model or not executor_model.strip():
                raise APIError(
                    "Configure an executor model before a live run.",
                    HTTPStatus.BAD_REQUEST,
                )
            workspace = ExecutionWorkspace.initialize(
                graph=graph,
                request=request,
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
            provider=selected_provider,
            executor_model_id=session_agents.get("executor"),
            hook_model_id=session_agents.get("hook"),
            reasoning=session_reasoning,
            record_model_calls=(
                record_model_calls if mode == "live" else False
            ),
            request_documents=list(request.documents),
            retain_documents=request.retain_documents,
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
            executor_model = record.executor_model_id
            _write_request_record(record)
            hook_model_id = record.hook_model_id or executor_model
            node_model, profile_key = self._build_model(
                selected_provider,
                executor_model,
                session_reasoning.get("executor"),
                credentials,
            )
            if (
                hook_model_id == executor_model
                and session_reasoning.get("hook") == session_reasoning.get("executor")
            ):
                hook_model = node_model
                hook_profile_key = profile_key
            else:
                hook_model, hook_profile_key = self._build_model(
                    selected_provider,
                    hook_model_id,
                    session_reasoning.get("hook"),
                    credentials,
                )
            checkpointer = InMemorySaver()
            executor = NodeExecutor(
                workspace=record.workspace,
                model=node_model,
                model_id=executor_model,
                profile_key=profile_key,
                checkpointer=checkpointer,
                reasoning_effort=session_reasoning.get("executor"),
                record_model_calls=record.record_model_calls,
            )
            hook = HookExecutor(
                workspace=record.workspace,
                model=hook_model,
                model_id=hook_model_id,
                profile_key=hook_profile_key,
                checkpointer=checkpointer,
                reasoning_effort=session_reasoning.get("hook"),
                record_model_calls=record.record_model_calls,
            )
            record.coordinator = ExecutionCoordinator(
                workspace=record.workspace,
                executor=executor,
                hook=hook,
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
                    "retain_documents": record.retain_documents,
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

    def test_provider(self, provider: str, credentials: Any) -> dict[str, Any]:
        """Check one provider without making a billable model request."""

        if provider == "aws":
            return self.test_bedrock(BedrockCredentials.from_payload(credentials))
        if provider == "openrouter":
            api_key = _openrouter_api_key(credentials)
            if api_key is None:
                load_dotenv(DEFAULT_ENV_FILE, override=False)
                api_key = os.getenv("OPENROUTER_API_KEY")
            if not api_key:
                return {
                    "status": "failed",
                    "provider": "openrouter",
                    "models": [],
                    "error": (
                        "OpenRouter requires an API key in Settings or "
                        "OPENROUTER_API_KEY."
                    ),
                }
            try:
                _openrouter_json(OPENROUTER_KEY_URL, api_key)
                models = _openrouter_models(
                    _openrouter_json(OPENROUTER_MODELS_URL, api_key)
                )
            except HTTPError as error:
                return {
                    "status": "failed",
                    "provider": "openrouter",
                    "models": [],
                    "error": (
                        "OpenRouter rejected the connection request "
                        f"(HTTP {error.code}). Check the API key."
                    ),
                }
            except (
                json.JSONDecodeError,
                UnicodeDecodeError,
                URLError,
                ValueError,
            ) as error:
                return {
                    "status": "failed",
                    "provider": "openrouter",
                    "models": [],
                    "error": (
                        "OpenRouter model discovery failed "
                        f"({type(error).__name__})."
                    ),
                }
            return {
                "status": "ready",
                "provider": "openrouter",
                "models": models,
                "error": None,
            }
        if provider == "codex":
            try:
                with Codex() as client:
                    account = client.account()
                    models_response = (
                        client.models() if account.account is not None else None
                    )
                authenticated = models_response is not None
                return {
                    "status": "ready" if authenticated else "failed",
                    "provider": "codex",
                    "models": (
                        [
                            {
                                "id": model.model,
                                "name": model.display_name,
                                "provider": "OpenAI",
                                "streaming": True,
                                "reasoning_efforts": [
                                    option.reasoning_effort.value
                                    for option in model.supported_reasoning_efforts
                                ],
                            }
                            for model in models_response.data
                        ]
                        if models_response is not None
                        else []
                    ),
                    "error": None if authenticated else (
                        "Codex is not authenticated. Run python -m executor "
                        "codex-login."
                    ),
                }
            except Exception as error:
                return {
                    "status": "failed",
                    "provider": "codex",
                    "models": [],
                    "error": f"Codex app-server check failed ({type(error).__name__}).",
                }
        raise APIError(
            f"Provider must be one of {sorted(SUPPORTED_MODEL_PROVIDERS)}.",
            HTTPStatus.BAD_REQUEST,
        )

    def _validate_agent_models(
        self,
        agents: dict[str, Any] | None,
        provider: ModelProvider = "aws",
    ) -> dict[str, str | None]:
        """Validate session model selections without persisting them."""

        configured_settings = load_agent_model_settings().agents
        configured = {
            role: settings.model_for(provider)
            for role, settings in configured_settings.items()
        }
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

    def _validate_reasoning(
        self,
        reasoning: dict[str, Any] | None,
        provider: ModelProvider,
    ) -> dict[str, str | None]:
        configured_settings = load_agent_model_settings().agents
        normalized = {
            role: settings.reasoning_for(provider)
            for role, settings in configured_settings.items()
        }
        if reasoning is None:
            return normalized
        if not isinstance(reasoning, dict) or not set(reasoning).issubset(normalized):
            raise APIError("Reasoning settings are invalid.", HTTPStatus.BAD_REQUEST)
        supported = REASONING_EFFORTS.get(provider)
        for role, effort in reasoning.items():
            if effort is None:
                normalized[role] = None
            elif (
                not isinstance(effort, str)
                or supported is None
                or effort not in supported
            ):
                raise APIError(
                    f"Reasoning for agent '{role}' is not supported by {provider}.",
                    HTTPStatus.BAD_REQUEST,
                )
            else:
                normalized[role] = effort
        if provider == "codex" and any(value is None for value in normalized.values()):
            raise APIError(
                "Codex requires a reasoning level for every agent.",
                HTTPStatus.BAD_REQUEST,
            )
        return normalized

    def _build_model(
        self,
        provider: ModelProvider,
        model_id: str,
        reasoning_effort: str | None,
        credentials: Any,
    ) -> tuple[Any, str]:
        if provider == "codex":
            return (
                CodexAppServerChatModel(
                    model=model_id,
                    reasoning_effort=reasoning_effort,
                ),
                "codex-app-server",
            )
        if provider == "openrouter":
            api_key = _openrouter_api_key(credentials)
            if api_key is None:
                load_dotenv(DEFAULT_ENV_FILE, override=False)
                api_key = os.getenv("OPENROUTER_API_KEY")
            if not api_key:
                raise APIError(
                    "OpenRouter requires an API key in Settings or OPENROUTER_API_KEY.",
                    HTTPStatus.BAD_REQUEST,
                )
            arguments: dict[str, Any] = {"model": model_id, "api_key": api_key}
            if reasoning_effort is not None:
                arguments["reasoning"] = {"effort": reasoning_effort}
            return ChatOpenRouter(**arguments), "openrouter"

        aws_credentials = (
            credentials
            if isinstance(credentials, BedrockCredentials)
            else BedrockCredentials.from_payload(credentials)
        )
        client = create_bedrock_client(
            load_aws_settings(),
            session=aws_credentials.create_session(),
        )
        return (
            ChatBedrockConverse(
                model=model_id,
                client=client,
                bedrock_client=client,
            ),
            "amazon_bedrock",
        )

    def _resolve_package(self, package_text: str) -> Path:
        if not isinstance(package_text, str) or not package_text.strip():
            raise APIError("Select a graph package.", HTTPStatus.BAD_REQUEST)
        candidate = (PROJECT_ROOT / package_text).resolve()
        try:
            candidate.relative_to(GRAPH_SEARCH_ROOT.resolve())
        except ValueError as error:
            raise APIError(
                "Graph packages must be inside the graph directory.",
                HTTPStatus.BAD_REQUEST,
            ) from error
        if not candidate.is_dir():
            raise APIError(
                "The selected graph package does not exist.",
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
            configured_model = record.executor_model_id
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
                    result: dict[str, Any] = {
                        "summary": (
                            "Simulation completed this node without invoking "
                            "a model."
                        )
                    }
                    if outcome is not None:
                        result["outcome"] = outcome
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
                                    "provider": record.provider,
                                    "model": configured_model or "not-configured",
                                    "reasoning_effort": (
                                        record.reasoning.get("executor")
                                        or "simulation"
                                    ),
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
            elif path == "/api/executions":
                result = self.state.start_execution(
                    package_text=payload.get("package", ""),
                    request_payload=payload.get("request"),
                    mode=payload.get("mode", "simulate"),
                    provider=payload.get("provider", "aws"),
                    credentials=payload.get("credentials"),
                    agents=payload.get("agents"),
                    reasoning=payload.get("reasoning"),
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
            elif path == "/api/providers/check":
                self._send_json(self.state.test_provider(
                    payload.get("provider", ""),
                    payload.get("credentials"),
                ))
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
