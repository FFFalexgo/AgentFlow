import base64
import hashlib
import json
from http import HTTPStatus
from pathlib import Path
from threading import Thread
from urllib.request import urlopen

import pytest
import visualization.server as server_module
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langgraph.checkpoint.memory import InMemorySaver

from executor.validation import canonical_graph_hash
from provider import ModelSelection
from provider.aws_service import AWSSettings
from provider.config import ModelEntry, ModelSpec, ProviderConfig
from tests.executor.runtime_helpers import graph_document, node, write_package
from visualization.server import (
    APIError,
    BedrockCredentials,
    VisualizationState,
    create_server,
)

PACKAGE_PATH = "graph/package"
REVIEW_PATH = "graph/review"
POLICY_TEXT = "Intro.\n\nRule A.\n\nRule B.\n"
HOOK_MODULE = '''
from executor.hook import GraphHook, HookResult


class PreRunHook(GraphHook):
    def attempt(self):
        return HookResult()


class PostRunHook(GraphHook):
    def attempt(self):
        return HookResult()
'''


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def _write_executable_package(graph_root: Path) -> None:
    package = write_package(
        graph_root,
        entries=["check"],
        nodes={"check": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
            "post_run": "hooks/runtime_hooks.py:PostRunHook",
        },
        hook_module=HOOK_MODULE,
    )
    # The server treats a package as executable when memory.md exists.
    (package / "memory.md").write_text("# Memory\n", encoding="utf-8")
    (package / "policy.md").write_text(POLICY_TEXT, encoding="utf-8")
    graph = json.loads((package / "graph.json").read_text(encoding="utf-8"))
    graph["policy_sources"]["policy"]["uri"] = "policy.md"
    _write_json(package / "graph.json", graph)
    overlay = json.loads((package / "overlay.json").read_text(encoding="utf-8"))
    overlay["overlay_metadata"]["target_graph"]["graph_hash"] = canonical_graph_hash(graph)
    _write_json(package / "overlay.json", overlay)


def _write_review_package(package: Path) -> None:
    """A graph with a policy and block registry but no executor files."""

    package.mkdir(parents=True)
    (package / "policy.md").write_text(POLICY_TEXT, encoding="utf-8")
    graph = graph_document(nodes={"base_check": node("process")}, entries=["base_check"])
    graph["policy_sources"]["policy"]["uri"] = "policy.md"
    graph["nodes"]["base_check"]["policy_refs"] = [
        {"source_id": "policy", "segment_id": "section", "block_refs": ["PB-0003"]}
    ]
    _write_json(package / "graph.json", graph)
    texts = ["Intro.\n\n", "Rule A.\n\n", "Rule B.\n"]
    _write_json(package / "block-registry.json", {
        "status": "needs_review",
        "policy": {
            "policy_id": "review_policy",
            "content_hash": f"sha256:{hashlib.sha256(POLICY_TEXT.encode()).hexdigest()}",
        },
        "blocks": [
            {"block_id": f"PB-000{index}", "text": text}
            for index, text in enumerate(texts, start=1)
        ],
    })


@pytest.fixture(autouse=True)
def synthetic_graph_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Serve synthetic packages from tmp_path instead of the repository's graphs."""

    project_root = tmp_path.resolve()
    graph_root = project_root / "graph"
    monkeypatch.setattr(server_module, "PROJECT_ROOT", project_root)
    monkeypatch.setattr(server_module, "GRAPH_SEARCH_ROOTS", (graph_root,))
    _write_executable_package(graph_root)
    _write_review_package(graph_root / "review")


def run_request(
    text: str,
    documents: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return {
        "text": text,
        "copy_user_docs": False,
        "documents": documents or [],
    }


def configured_models() -> ProviderConfig:
    """Two Bedrock models whose `low_thinking` alias carries a distinguishable parameter."""

    def entry(model_id: str) -> ModelEntry:
        spec = ModelSpec("bedrock", model_id, {"max_tokens": 123})
        return ModelEntry(spec, {"low_thinking": spec})

    return ProviderConfig(
        models={name: entry(name) for name in ("session-executor-model", "session-hook-model")},
        role_defaults={
            "agent": ModelSelection("session-executor-model", "low_thinking"),
            "hook": ModelSelection("session-hook-model", "low_thinking"),
        },
    )


def test_static_frontend_bundle_is_packaged() -> None:
    static_root = server_module.STATIC_ROOT

    assert (static_root / "index.html").is_file()
    assert next((static_root / "assets").glob("*.js"), None) is not None
    assert next((static_root / "assets").glob("*.css"), None) is not None


def test_server_serves_packaged_frontend() -> None:
    server = create_server("127.0.0.1", 0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        with urlopen(f"http://{host}:{port}/", timeout=5) as response:
            content = response.read().decode("utf-8")
        assert response.status == HTTPStatus.OK
        assert '<div id="root"></div>' in content
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_load_graph_returns_validated_graph_and_overlay_layers() -> None:
    state = VisualizationState(simulation_delay=0)

    document = state.load_graph(PACKAGE_PATH)

    assert document["graph_metadata"]["graph_id"] == "runtime_test_graph"
    assert document["package"]["path"] == PACKAGE_PATH
    assert document["package"]["has_overlay"] is True
    assert [item["path"] for item in document["package"]["resources"]] == ["case.txt"]
    assert document["overlay"]["hooks"] == {
        "pre_run": {
            "hook_class": "hooks/runtime_hooks.py:PreRunHook",
            "max_attempts": 3,
        },
        "post_run": {
            "hook_class": "hooks/runtime_hooks.py:PostRunHook",
            "max_attempts": 3,
        },
    }


def test_load_policy_returns_original_markdown() -> None:
    state = VisualizationState()

    policy = state.load_policy(PACKAGE_PATH)

    assert policy["source"] == f"{PACKAGE_PATH}/policy.md"
    assert policy["title"] == "Test policy"
    assert policy["content"] == POLICY_TEXT


def test_load_labeled_review_graph_without_executor_package_files() -> None:
    state = VisualizationState()

    document = state.load_graph(REVIEW_PATH)
    registry = state.load_package_block_registry(REVIEW_PATH)

    assert document["package"]["review_only"] is True
    assert document["nodes"]["base_check"]["policy_refs"][0]["block_refs"] == ["PB-0003"]
    assert registry["blocks"][2]["block_id"] == "PB-0003"


def test_bootstrap_omits_legacy_input_catalog() -> None:
    bootstrap = VisualizationState().bootstrap()

    assert "input_packages" not in bootstrap


def test_bootstrap_exposes_aws_configuration() -> None:
    bootstrap = VisualizationState().bootstrap()

    assert bootstrap["provider"] == "aws"
    assert set(bootstrap["providerAgents"]) == {"aws"}
    assert bootstrap["agents"] == bootstrap["providerAgents"]["aws"]
    assert set(bootstrap["agents"]) == {"agent", "hook", "others"}


def test_temporary_credentials_require_access_key_pair() -> None:
    with pytest.raises(APIError) as error:
        BedrockCredentials.from_payload(
            {
                "access_key_id": "temporary-access-key",
                "secret_access_key": "",
                "session_token": "",
            }
        )

    assert error.value.status == HTTPStatus.BAD_REQUEST


def test_bedrock_check_does_not_return_temporary_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, str] = {}
    client_arguments: dict[str, object] = {}

    class FakeClient:
        def list_foundation_models(self, **_: str) -> dict[str, list[object]]:
            return {"modelSummaries": []}

    class FakeSession:
        def __init__(self, **arguments: str) -> None:
            captured.update(arguments)

        def client(self, *_: object, **arguments: object) -> FakeClient:
            client_arguments.update(arguments)
            return FakeClient()

    monkeypatch.setattr(
        server_module,
        "load_aws_settings",
        lambda: AWSSettings(aws_ca_bundle=Path("corp_ca_bundle.pem")),
    )
    monkeypatch.setattr("visualization.server.boto3.Session", FakeSession)
    credentials = BedrockCredentials.from_payload(
        {
            "access_key_id": "test-access",
            "secret_access_key": "test-secret",
            "session_token": "test-token",
        }
    )

    result = VisualizationState().test_bedrock(credentials)

    assert captured["aws_access_key_id"] == "test-access"
    assert str(client_arguments["verify"]).endswith("corp_ca_bundle.pem")
    assert result["status"] == "ready"
    assert "test-secret" not in str(result)


def test_simulation_exposes_node_transitions_and_finalized_history() -> None:
    state = VisualizationState(simulation_delay=0)

    state.start_execution(
        package_text=PACKAGE_PATH,
        request_payload=run_request("Evaluate this paystub request."),
        mode="simulate",
        record_model_calls=True,
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)
    snapshot = state.execution_snapshot()

    assert snapshot["status"] == "completed"
    assert snapshot["current_node_id"] is None
    assert snapshot["current_hook_id"] is None
    assert snapshot["history"]
    assert snapshot["hook_history"] == []
    assert all(entry["status"] == "completed" for entry in snapshot["history"])
    assert snapshot["history"][0]["node_id"] == (
        state.current.graph_document["entry_nodes"][0]
    )
    assert snapshot["usage"] is None
    assert snapshot["current_usage"] is None
    assert snapshot["record_model_calls"] is False


def test_execution_rejects_non_boolean_model_call_option() -> None:
    with pytest.raises(APIError, match="must be a boolean"):
        VisualizationState().start_execution(
            package_text=PACKAGE_PATH,
            request_payload=run_request("Preview this request."),
            mode="simulate",
            record_model_calls="true",
        )


def test_execution_usage_sums_nodes_hooks_and_current_attempt() -> None:
    finalized = {
        "usage": {
            "model_call_count": 2,
            "tool_call_counts": {"read_file": 2, "grep": 1},
            "input_tokens": 100,
            "output_tokens": 20,
            "cache_read_tokens": 40,
            "cache_write_tokens": 10,
            "model_latency_ms": 125,
        }
    }
    current = {
        "model_call_count": 1,
        "tool_call_counts": {"read_file": 1, "write_file": 1},
        "input_tokens": 50,
        "output_tokens": 5,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "model_latency_ms": 75,
    }
    hook = {
        "usage": {
            "model_call_count": 1,
            "tool_call_counts": {"grep": 1},
            "input_tokens": 25,
            "output_tokens": 10,
            "cache_read_tokens": 5,
            "cache_write_tokens": 0,
            "model_latency_ms": 50,
        }
    }

    assert server_module._aggregate_usage([finalized, hook], current) == {
        "model_call_count": 4,
        "tool_call_counts": {
            "read_file": 3,
            "grep": 2,
            "write_file": 1,
        },
        "input_tokens": 175,
        "output_tokens": 35,
        "cache_read_tokens": 45,
        "cache_write_tokens": 10,
        "model_latency_ms": 250,
    }


def test_live_execution_uses_session_model_selection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator_arguments: dict[str, object] = {}
    executor_arguments: list[dict[str, object]] = []
    request_directory = tmp_path / "request"
    request_directory.mkdir()

    class FakeHistory:
        entries: list[object] = []
        hook_entries: list[object] = []

    class FakeWorkspace:
        execution_id = "exec_20260809_120000"
        request_path = request_directory / "request.json"
        request_record: dict[str, object] = {}
        request_documents: tuple[object, ...] = ()
        root = tmp_path
        source_root = tmp_path
        history = FakeHistory()

    class FakeCoordinator:
        current_node_id = None

        def __init__(self, **arguments: object) -> None:
            coordinator_arguments.update(arguments)

        def run(self) -> str:
            return "completed"

    class FakeExecutor:
        def __init__(self, **arguments: object) -> None:
            executor_arguments.append(arguments)
            self.workspace = arguments["workspace"]

    def initialize(**arguments: object) -> FakeWorkspace:
        request = arguments["request"]
        workspace = FakeWorkspace()
        workspace.request_record = request.metadata()  # type: ignore[union-attr]
        workspace.request_documents = request.documents  # type: ignore[union-attr]
        return workspace

    monkeypatch.setattr(server_module.ExecutionWorkspace, "initialize", initialize)
    monkeypatch.setattr(server_module, "ExecutionCoordinator", FakeCoordinator)
    monkeypatch.setattr(server_module, "NodeExecutor", FakeExecutor)
    monkeypatch.setattr(
        server_module,
        "create_bedrock_client",
        lambda *_, **__: object(),
    )
    built_arguments: list[dict[str, object]] = []

    def create_model(**arguments: object) -> FakeMessagesListChatModel:
        built_arguments.append(arguments)
        return FakeMessagesListChatModel(responses=[], name=arguments["model_id"])

    monkeypatch.setattr(server_module, "create_bedrock_model", create_model)
    monkeypatch.setattr(
        BedrockCredentials,
        "create_session",
        lambda _: object(),
    )
    monkeypatch.setattr(server_module, "load_provider_config", lambda: configured_models())
    state = VisualizationState(simulation_delay=0)

    state.start_execution(
        package_text=PACKAGE_PATH,
        request_payload=run_request(
            "Evaluate this paystub request.",
            [
                {
                    "name": "paystub.png",
                    "media_type": "image/png",
                    "content_base64": base64.b64encode(
                        b"image-bytes"
                    ).decode(),
                }
            ],
        ),
        mode="live",
        agents={
            "agent": "session-executor-model",
            "hook": "session-hook-model",
        },
        record_model_calls=True,
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)

    configured = executor_arguments[0]
    assert set(configured) == {"workspace", "checkpointer"}
    assert isinstance(configured["checkpointer"], InMemorySaver)
    assert set(coordinator_arguments) == {
        "workspace",
        "node_executor",
        "hook_executor",
        "provider_session",
    }
    assert coordinator_arguments["workspace"] is configured["workspace"]
    assert isinstance(coordinator_arguments["node_executor"], FakeExecutor)
    session = coordinator_arguments["provider_session"]
    hook_executor = coordinator_arguments["hook_executor"]
    assert hook_executor.provider_session is session
    assert hook_executor.checkpointer is configured["checkpointer"]
    handles = {
        role: session.resolve(session.default(role), scope="exec/test")
        for role in ("agent", "hook")
    }
    assert [handle.model.name for handle in handles.values()] == [
        "session-executor-model",
        "session-hook-model",
    ]
    assert [handle.metadata.model_id for handle in handles.values()] == [
        "session-executor-model",
        "session-hook-model",
    ]
    # The role default alias supplies the configured parameters.
    assert [handle.metadata.alias for handle in handles.values()] == ["low_thinking"] * 2
    assert [handle.metadata.parameters for handle in handles.values()] == [{"max_tokens": 123}] * 2
    assert [arguments["model_kwargs"] for arguments in built_arguments] == [{"max_tokens": 123}] * 2
    assert state.execution_snapshot()["status"] == "completed"
    assert state.current.request_documents[0].value == b"image-bytes"
    assert not (request_directory / "files").exists()
    saved = (request_directory / "request.json").read_text(
        encoding="utf-8"
    )
    assert "image-bytes" not in saved
    assert json.loads(saved)["documents"][0]["name"] == "paystub.png"

    state.start_execution(
        package_text=PACKAGE_PATH,
        request_payload=run_request("Run a second isolated execution."),
        mode="live",
        agents={"agent": "session-executor-model"},
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)
    assert len(executor_arguments) == 2
    assert executor_arguments[0]["checkpointer"] is not (
        executor_arguments[1]["checkpointer"]
    )

    state.start_execution(
        package_text=PACKAGE_PATH,
        request_payload=run_request("Clear the hook model."),
        mode="live",
        agents={"agent": "session-executor-model", "hook": None},
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)
    cleared = coordinator_arguments["provider_session"]
    assert cleared.default("hook").model == "session-hook-model"


def test_live_execution_rejects_a_model_without_the_role_default_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(server_module, "load_provider_config", lambda: configured_models())
    state = VisualizationState(simulation_delay=0)

    with pytest.raises(APIError, match="cannot run") as raised:
        state.start_execution(
            package_text=PACKAGE_PATH,
            request_payload=run_request("Run."),
            mode="live",
            agents={"agent": "unconfigured-model"},
        )
    assert raised.value.status == HTTPStatus.BAD_REQUEST
    assert state.current is None


def test_operator_message_is_retained_for_the_active_console_run() -> None:
    state = VisualizationState(simulation_delay=0)
    state.start_execution(
        package_text=PACKAGE_PATH,
        request_payload=run_request("Initial user request."),
        mode="simulate",
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)

    snapshot = state.add_message("Reviewer supplied the missing value.")

    assert [message["content"] for message in snapshot["messages"]] == [
        "Initial user request.",
        "Reviewer supplied the missing value.",
    ]


def test_operator_document_is_retained_only_in_session_memory(
    tmp_path: Path,
) -> None:
    state = VisualizationState(simulation_delay=0)
    state.start_execution(
        package_text=PACKAGE_PATH,
        request_payload=run_request("Initial user request."),
        mode="simulate",
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)

    class FakeHistory:
        entries = state.current.history
        hook_entries: list[object] = []

    class FakeWorkspace:
        request_path = tmp_path / "request" / "request.json"
        request_record = {
            "text": "Initial user request.",
            "copy_user_docs": False,
            "documents": [],
        }
        request_documents: tuple[object, ...] = ()
        root = tmp_path
        history = FakeHistory()

    FakeWorkspace.request_path.parent.mkdir()
    state.current.workspace = FakeWorkspace()  # type: ignore[assignment]
    snapshot = state.add_message(
        "",
        [
            {
                "name": "review.json",
                "media_type": "application/json",
                "content_base64": base64.b64encode(b'{"approved": true}').decode(),
            }
        ],
    )

    assert state.current.request_documents[-1].value == b'{"approved": true}'
    assert not (FakeWorkspace.request_path.parent / "files").exists()
    assert snapshot["messages"][-1]["documents"] == [
        {
            "name": "review.json",
            "media_type": "application/json",
            "size": 18,
        }
    ]
    saved = json.loads(
        FakeWorkspace.request_path.read_text(
            encoding="utf-8"
        )
    )
    assert saved["messages"][-1]["text"] == ""
    assert saved["documents"][-1]["name"] == "review.json"


def test_request_document_rejects_unsafe_filename() -> None:
    state = VisualizationState(simulation_delay=0)

    with pytest.raises(APIError) as error:
        state.start_execution(
            package_text=PACKAGE_PATH,
            request_payload=run_request(
                "Inspect the document.",
                [
                    {
                        "name": "../secret.txt",
                        "content_base64": base64.b64encode(b"unsafe").decode(),
                    }
                ],
            ),
            mode="simulate",
        )

    assert error.value.status == HTTPStatus.BAD_REQUEST


def test_visualization_rejects_workspace_document_retention() -> None:
    state = VisualizationState(simulation_delay=0)
    request = run_request("Inspect the document.")
    request["copy_user_docs"] = True

    with pytest.raises(APIError, match="ephemeral request documents only"):
        state.start_execution(
            package_text=PACKAGE_PATH,
            request_payload=request,
            mode="simulate",
        )


def test_package_resolution_rejects_paths_outside_project() -> None:
    state = VisualizationState()

    with pytest.raises(APIError) as error:
        state.load_graph("../outside")

    assert error.value.status == HTTPStatus.BAD_REQUEST
