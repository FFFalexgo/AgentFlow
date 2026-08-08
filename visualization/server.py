"""Serve the local executor visualization and its JSON API."""

import argparse
import base64
import binascii
import json
import mimetypes
import re
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlsplit

import boto3
from dotenv import load_dotenv
from langchain_aws import ChatBedrockConverse
from langgraph.checkpoint.memory import InMemorySaver

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = PROJECT_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from aws.bedrock import create_bedrock_client
from aws.settings import (
    DEFAULT_ENV_FILE,
    load_aws_settings,
    load_bedrock_model_ids,
)
from executor.agent.deepagent import NodeExecutor
from executor.graph import PolicyGraph
from executor.hooks import HookExecutor
from executor.runtime import ExecutionCoordinator
from executor.user_input import UserInputSource
from executor.workspace import ExecutionWorkspace

STATIC_ROOT = Path(__file__).resolve().parent / "frontend" / "dist"
GRAPH_SEARCH_ROOT = PROJECT_ROOT / "graph"
INPUT_SEARCH_ROOT = PROJECT_ROOT / "input"
MAX_REQUEST_BYTES = 2_000_000
MAX_ATTACHMENT_REQUEST_BYTES = 18_000_000
MAX_ATTACHMENT_BYTES = 12_000_000
MAX_ATTACHMENTS = 10
MAX_IMPORT_REQUEST_BYTES = 36_000_000
MAX_IMPORTED_BYTES = 24_000_000
MAX_IMPORTED_FILES = 500
SAFE_AGENT_ROLE = re.compile(r"^[a-z][a-z0-9_-]*$")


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


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _decode_attachments(
    payload: Any,
    start_index: int = 0,
) -> list[UserInputSource]:
    if payload is None:
        return []
    if not isinstance(payload, list):
        raise APIError(
            "The attachments field must be a list.",
            HTTPStatus.BAD_REQUEST,
        )
    if len(payload) > MAX_ATTACHMENTS:
        raise APIError(
            f"A request may include at most {MAX_ATTACHMENTS} attachments.",
            HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
        )

    attachments: list[UserInputSource] = []
    seen_names: set[str] = set()
    total_bytes = 0
    for entry in payload:
        if not isinstance(entry, dict):
            raise APIError(
                "Each attachment must be an object.",
                HTTPStatus.BAD_REQUEST,
            )
        name = entry.get("name")
        media_type = entry.get("media_type")
        content_text = entry.get("content_base64")
        if (
            not isinstance(name, str)
            or not name
            or len(name) > 255
            or name in {".", ".."}
            or Path(name).name != name
            or Path(name).is_absolute()
            or "/" in name
            or "\\" in name
        ):
            raise APIError(
                "An attachment filename is invalid.",
                HTTPStatus.BAD_REQUEST,
            )
        name_key = name.casefold()
        if name_key in seen_names:
            raise APIError(
                "Attachment filenames must be unique.",
                HTTPStatus.BAD_REQUEST,
            )
        seen_names.add(name_key)
        if not isinstance(content_text, str):
            raise APIError(
                "Attachment content must be base64 text.",
                HTTPStatus.BAD_REQUEST,
            )
        try:
            content = base64.b64decode(content_text, validate=True)
        except (binascii.Error, ValueError) as error:
            raise APIError(
                "Attachment content is not valid base64.",
                HTTPStatus.BAD_REQUEST,
            ) from error
        total_bytes += len(content)
        if total_bytes > MAX_ATTACHMENT_BYTES:
            raise APIError(
                "Request attachments are too large.",
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )
        if not isinstance(media_type, str) or not media_type:
            media_type = mimetypes.guess_type(name)[0]
        attachments.append(
            UserInputSource(
                reference=f"session://user-input/{start_index + len(attachments)}",
                name=name,
                media_type=media_type or "application/octet-stream",
                kind="memory",
                value=content,
            )
        )
    return attachments


def _attachment_summaries(
    attachments: list[UserInputSource],
) -> list[dict[str, Any]]:
    return [attachment.summary() for attachment in attachments]


def _manifest_sources(input_package: Path | None) -> list[UserInputSource]:
    if input_package is None:
        return []
    manifest_path = input_package / "user_input.json"
    if not manifest_path.is_file():
        return []
    try:
        entries = json.loads(
            manifest_path.read_text(encoding="utf-8")
        ).get("sources", [])
    except (json.JSONDecodeError, OSError, AttributeError) as error:
        raise APIError(
            "The selected user_input.json could not be read.",
            HTTPStatus.BAD_REQUEST,
        ) from error

    sources: list[UserInputSource] = []
    for index, entry in enumerate(entries):
        path_text = entry.get("path")
        url = entry.get("url")
        if path_text:
            path = Path(path_text)
            path = path if path.is_absolute() else PROJECT_ROOT / path
            path = path.resolve()
            if not path.is_file():
                raise APIError(
                    f"User input path was not found: {path_text}",
                    HTTPStatus.BAD_REQUEST,
                )
            sources.append(
                UserInputSource(
                    reference=f"source://user-input/{index}",
                    name=path.name,
                    media_type=(
                        mimetypes.guess_type(path.name)[0]
                        or "application/octet-stream"
                    ),
                    kind="path",
                    value=path,
                )
            )
        elif url:
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"}:
                raise APIError(
                    "User input URLs must use HTTP or HTTPS.",
                    HTTPStatus.BAD_REQUEST,
                )
            name = Path(unquote(parsed.path)).name or parsed.netloc
            sources.append(
                UserInputSource(
                    reference=f"source://user-input/{index}",
                    name=name,
                    media_type=(
                        mimetypes.guess_type(name)[0]
                        or "application/octet-stream"
                    ),
                    kind="url",
                    value=url,
                )
            )
    return sources


@dataclass(slots=True)
class ExecutionRecord:
    """Mutable state for the one execution displayed by the console."""

    execution_id: str
    package_path: Path
    input_package_path: Path | None
    graph_document: dict[str, Any]
    mode: str
    executor_model_id: str | None
    hook_model_id: str | None
    status: str = "starting"
    started_at: str = field(default_factory=_utc_now)
    completed_at: str | None = None
    current_node_id: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    input_sources: list[UserInputSource] = field(default_factory=list)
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

    return {
        field: sum(int(usage[field]) for usage in usages)
        for field in (
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "model_latency_ms",
        )
    }


def _write_user_input(record: ExecutionRecord) -> None:
    if record.workspace is None:
        return
    document = {
        "messages": [
            {
                "text": message["content"],
                "attachments": message.get("attachments", []),
            }
            for message in record.messages
        ],
        "sources": [source.summary() for source in record.input_sources],
    }
    (record.workspace.inputs_directory / "user_input.json").write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


class VisualizationState:
    """Coordinate validated packages, executor runs, and UI state."""

    def __init__(
        self,
        *,
        simulation_delay: float = 0.55,
        input_root: Path | str | None = None,
    ) -> None:
        self.simulation_delay = simulation_delay
        self.input_root = Path(input_root or INPUT_SEARCH_ROOT).resolve()
        self.lock = threading.RLock()
        self.current: ExecutionRecord | None = None

    def bootstrap(self) -> dict[str, Any]:
        """Return sanitized configuration required for first render."""

        settings = load_aws_settings()
        packages = self.list_packages()
        policy_ids = sorted({package["policy_id"] for package in packages})
        return {
            "packages": packages,
            "input_packages": [
                input_package
                for policy_id in policy_ids
                for input_package in self.list_input_packages(policy_id)
            ],
            "aws": {
                **settings.sanitized_diagnostics(),
                "status": "not_tested",
            },
            "agents": load_bedrock_model_ids(),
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

    def list_input_packages(self, policy_id: str) -> list[dict[str, str]]:
        """List reusable execution-input directories for one policy."""

        policy_root = self.input_root / policy_id
        if not policy_root.is_dir():
            return []
        return [
            {
                "path": (
                    Path("input") / policy_id / input_package.name
                ).as_posix(),
                "name": input_package.name,
                "policy_id": policy_id,
            }
            for input_package in sorted(policy_root.iterdir())
            if input_package.is_dir() and not input_package.is_symlink()
        ]

    def import_input_package(
        self,
        package_text: str,
        name: str,
        files: Any,
    ) -> dict[str, str]:
        """Import a bounded browser-selected folder below the input root."""

        package_path = self._resolve_package(package_text)
        policy_id = PolicyGraph.load(package_path).policy_id
        if not isinstance(name, str) or not name.strip():
            raise APIError(
                "The imported folder must have a name.",
                HTTPStatus.BAD_REQUEST,
            )
        name = name.strip()
        if (
            name in {".", ".."}
            or Path(name).name != name
            or Path(name).is_absolute()
            or "/" in name
            or "\\" in name
        ):
            raise APIError(
                "The imported folder name is invalid.",
                HTTPStatus.BAD_REQUEST,
            )
        if not isinstance(files, list) or not files:
            raise APIError(
                "Select a folder containing at least one file.",
                HTTPStatus.BAD_REQUEST,
            )
        if len(files) > MAX_IMPORTED_FILES:
            raise APIError(
                f"An input folder may contain at most {MAX_IMPORTED_FILES} files.",
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )

        decoded_files: list[tuple[PurePosixPath, bytes]] = []
        seen_paths: set[str] = set()
        total_bytes = 0
        for file_entry in files:
            if not isinstance(file_entry, dict):
                raise APIError(
                    "Each imported file must be an object.",
                    HTTPStatus.BAD_REQUEST,
                )
            path_text = file_entry.get("path")
            content_text = file_entry.get("content_base64")
            if (
                not isinstance(path_text, str)
                or not path_text
                or "\\" in path_text
            ):
                raise APIError(
                    "An imported file path is invalid.",
                    HTTPStatus.BAD_REQUEST,
                )
            relative_path = PurePosixPath(path_text)
            if relative_path.is_absolute() or any(
                part in {"", ".", ".."} for part in relative_path.parts
            ):
                raise APIError(
                    "Imported files must stay inside the selected folder.",
                    HTTPStatus.BAD_REQUEST,
                )
            path_key = relative_path.as_posix().casefold()
            if path_key in seen_paths:
                raise APIError(
                    "The imported folder contains duplicate file paths.",
                    HTTPStatus.BAD_REQUEST,
                )
            seen_paths.add(path_key)
            if not isinstance(content_text, str):
                raise APIError(
                    "Imported file content must be base64 text.",
                    HTTPStatus.BAD_REQUEST,
                )
            try:
                content = base64.b64decode(content_text, validate=True)
            except (binascii.Error, ValueError) as error:
                raise APIError(
                    "Imported file content is not valid base64.",
                    HTTPStatus.BAD_REQUEST,
                ) from error
            total_bytes += len(content)
            if total_bytes > MAX_IMPORTED_BYTES:
                raise APIError(
                    "The selected input folder is too large.",
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                )
            decoded_files.append((relative_path, content))

        policy_root = (self.input_root / policy_id).resolve()
        destination = (policy_root / name).resolve()
        if destination.parent != policy_root:
            raise APIError(
                "The imported folder must stay inside the policy input root.",
                HTTPStatus.BAD_REQUEST,
            )
        policy_root.mkdir(parents=True, exist_ok=True)
        if destination.exists():
            raise APIError(
                f"Input folder '{name}' already exists.",
                HTTPStatus.CONFLICT,
            )
        try:
            with tempfile.TemporaryDirectory(
                prefix=".agentflow-import-",
                dir=policy_root,
            ) as temporary_directory:
                temporary_root = Path(temporary_directory)
                for relative_path, content in decoded_files:
                    target = temporary_root.joinpath(*relative_path.parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
                temporary_root.replace(destination)
        except OSError as error:
            raise APIError(
                "The input folder could not be imported.",
                HTTPStatus.BAD_REQUEST,
            ) from error
        return {
            "path": (Path("input") / policy_id / name).as_posix(),
            "name": name,
            "policy_id": policy_id,
        }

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
        user_request: str,
        mode: str,
        input_package_text: str = "",
        credentials: BedrockCredentials | None = None,
        agents: dict[str, Any] | None = None,
        attachments: Any = None,
    ) -> dict[str, Any]:
        """Start a simulated preview or the real ExecutionCoordinator."""

        if mode not in {"simulate", "live"}:
            raise APIError(
                "Execution mode must be 'simulate' or 'live'.",
                HTTPStatus.BAD_REQUEST,
            )
        if not isinstance(user_request, str):
            raise APIError(
                "The user request must be text.",
                HTTPStatus.BAD_REQUEST,
            )
        user_request = user_request.strip()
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
        input_package_path = self._resolve_input_package(
            input_package_text,
            graph.policy_id,
        )
        manifest_sources = _manifest_sources(input_package_path)
        decoded_attachments = _decode_attachments(
            attachments,
            len(manifest_sources),
        )
        if (
            not user_request
            and not decoded_attachments
            and not input_package_path
        ):
            raise APIError(
                "Add a user request, attachment, or execution input.",
                HTTPStatus.BAD_REQUEST,
            )
        graph_document = self.load_graph(package_text)
        session_agents = self._validate_agent_models(agents)
        execution_id = (
            f"console-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-"
            f"{uuid.uuid4().hex[:6]}"
        )
        record = ExecutionRecord(
            execution_id=execution_id,
            package_path=package_path,
            input_package_path=input_package_path,
            graph_document=graph_document,
            mode=mode,
            executor_model_id=session_agents.get("executor"),
            hook_model_id=session_agents.get("hook"),
            input_sources=[*manifest_sources, *decoded_attachments],
        )
        record.messages.append(
            {
                "role": "user",
                "content": user_request,
                "received_at": _utc_now(),
                "attachments": _attachment_summaries(decoded_attachments),
            }
        )

        if mode == "live":
            executor_model = record.executor_model_id
            if not executor_model or not executor_model.strip():
                raise APIError(
                    "Configure an executor model before a live run.",
                    HTTPStatus.BAD_REQUEST,
                )
            with tempfile.TemporaryDirectory(prefix="executor-console-") as temp:
                inputs = input_package_path or Path(temp)
                record.workspace = ExecutionWorkspace.initialize(
                    execution_id=execution_id,
                    source_inputs_directory=inputs,
                    graph=graph,
                )
            _write_user_input(record)
            client = create_bedrock_client(
                load_aws_settings(),
                session=(credentials or BedrockCredentials()).create_session(),
            )
            node_model = ChatBedrockConverse(
                model=executor_model,
                client=client,
                bedrock_client=client,
            )
            hook_model_id = record.hook_model_id or executor_model
            hook_model = (
                node_model
                if hook_model_id == executor_model
                else ChatBedrockConverse(
                    model=hook_model_id,
                    client=client,
                    bedrock_client=client,
                )
            )
            checkpointer = InMemorySaver()
            executor = NodeExecutor(
                workspace=record.workspace,
                model=node_model,
                model_id=executor_model,
                profile_key="amazon_bedrock",
                checkpointer=checkpointer,
                user_input_sources=record.input_sources,
            )
            hook = HookExecutor(
                workspace=record.workspace,
                model=hook_model,
                model_id=hook_model_id,
                profile_key="amazon_bedrock",
                checkpointer=checkpointer,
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
                    "input_package": None,
                    "history": [],
                    "hook_history": [],
                    "messages": [],
                    "usage": None,
                    "current_usage": None,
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
                "input_package": (
                    (
                        Path("input")
                        / record.graph_document["graph_metadata"]["policy_id"]
                        / record.input_package_path.name
                    ).as_posix()
                    if record.input_package_path is not None
                    else None
                ),
                "mode": record.mode,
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
        attachments: Any = None,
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
            decoded_attachments = _decode_attachments(
                attachments,
                len(self.current.input_sources),
            )
            if not content and not decoded_attachments:
                raise APIError(
                    "Message cannot be empty.",
                    HTTPStatus.BAD_REQUEST,
                )
            message = {
                "role": "user",
                "content": content,
                "received_at": _utc_now(),
                "attachments": _attachment_summaries(decoded_attachments),
            }
            self.current.messages.append(message)
            self.current.input_sources.extend(decoded_attachments)
            _write_user_input(self.current)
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
            "aws": settings.sanitized_diagnostics(),
            "models": models,
            "error": None,
        }

    def _validate_agent_models(
        self,
        agents: dict[str, Any] | None,
    ) -> dict[str, str | None]:
        """Validate session model selections without persisting them."""

        configured = load_bedrock_model_ids()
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

    def _resolve_input_package(
        self,
        input_package_text: str,
        policy_id: str,
    ) -> Path | None:
        if not isinstance(input_package_text, str):
            raise APIError(
                "The input package path must be a string.",
                HTTPStatus.BAD_REQUEST,
            )
        if not input_package_text.strip():
            return None
        reference = PurePosixPath(input_package_text)
        if (
            len(reference.parts) != 3
            or reference.parts[:2] != ("input", policy_id)
        ):
            raise APIError(
                "Execution inputs must be an immediate child of "
                f"input/{policy_id}.",
                HTTPStatus.BAD_REQUEST,
            )
        policy_root = (self.input_root / policy_id).resolve()
        unresolved_candidate = policy_root / reference.name
        if unresolved_candidate.is_symlink():
            raise APIError(
                "The selected execution input does not exist.",
                HTTPStatus.NOT_FOUND,
            )
        candidate = unresolved_candidate.resolve()
        if candidate.parent != policy_root:
            raise APIError(
                "Execution inputs must be an immediate child of "
                f"input/{policy_id}.",
                HTTPStatus.BAD_REQUEST,
            )
        if not candidate.is_dir() or candidate.is_symlink():
            raise APIError(
                "The selected execution input does not exist.",
                HTTPStatus.NOT_FOUND,
            )
        return candidate

    def _run_live(self, record: ExecutionRecord) -> None:
        try:
            if record.coordinator is None:
                raise RuntimeError("Execution coordinator was not initialized.")
            status = record.coordinator.run()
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
                                    "model": configured_model or "not-configured",
                                    "reasoning_effort": "simulation",
                                },
                                "usage": None,
                                "skill_calls": [],
                                "tool_calls": [],
                                "errors": [],
                                "approvals": [],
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
                MAX_IMPORT_REQUEST_BYTES
                if path == "/api/input-packages"
                else (
                    MAX_ATTACHMENT_REQUEST_BYTES
                    if path in {"/api/executions", "/api/messages"}
                    else MAX_REQUEST_BYTES
                )
            )
            payload = self._read_json(request_limit)
            if path == "/api/graph":
                self._send_json(self.state.load_graph(payload.get("package", "")))
            elif path == "/api/policy":
                self._send_json(self.state.load_policy(payload.get("package", "")))
            elif path == "/api/input-packages":
                self._send_json(
                    self.state.import_input_package(
                        payload.get("package", ""),
                        payload.get("name", ""),
                        payload.get("files"),
                    ),
                    HTTPStatus.CREATED,
                )
            elif path == "/api/executions":
                result = self.state.start_execution(
                    package_text=payload.get("package", ""),
                    input_package_text=payload.get("input_package", ""),
                    user_request=payload.get("user_request", ""),
                    mode=payload.get("mode", "simulate"),
                    credentials=BedrockCredentials.from_payload(
                        payload.get("credentials")
                    ),
                    agents=payload.get("agents"),
                    attachments=payload.get("attachments"),
                )
                self._send_json(result, HTTPStatus.ACCEPTED)
            elif path == "/api/messages":
                self._send_json(
                    self.state.add_message(
                        payload.get("content", ""),
                        payload.get("attachments"),
                    ),
                    HTTPStatus.CREATED,
                )
            elif path == "/api/aws/check":
                self._send_json(
                    self.state.test_bedrock(
                        BedrockCredentials.from_payload(
                            payload.get("credentials")
                        )
                    )
                )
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
    parser.add_argument(
        "--input-root",
        type=Path,
        default=INPUT_SEARCH_ROOT,
        help="Reusable execution-input root (default: project input directory).",
    )
    arguments = parser.parse_args()
    server = create_server(
        arguments.host,
        arguments.port,
        state=VisualizationState(input_root=arguments.input_root),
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
