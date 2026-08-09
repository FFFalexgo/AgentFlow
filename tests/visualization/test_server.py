import base64
import json
from http import HTTPStatus
from pathlib import Path

import pytest
import visualization.server as server_module
from langgraph.checkpoint.memory import InMemorySaver

from visualization.server import (
    APIError,
    BedrockCredentials,
    VisualizationState,
)

PACKAGE_PATH = "graph/DLMLFRAUD-124-PAYSTUB"
POLICY_ID = "dlmlfraud_124_paystub"


def test_static_frontend_bundle_is_packaged() -> None:
    static_root = server_module.STATIC_ROOT

    assert (static_root / "index.html").is_file()
    assert next((static_root / "assets").glob("*.js"), None) is not None
    assert next((static_root / "assets").glob("*.css"), None) is not None


def test_load_graph_returns_validated_graph_and_overlay_layers() -> None:
    state = VisualizationState(simulation_delay=0)

    document = state.load_graph(PACKAGE_PATH)

    assert document["graph_metadata"]["graph_id"] == "paystub_checks"
    assert document["package"]["path"] == PACKAGE_PATH
    assert document["package"]["has_overlay"] is True
    node_id = "check_1_1_side_by_side_template"
    assert "guidance" not in document["nodes"][node_id]
    assert document["overlay"]["nodes"][node_id]["guidance"]


def test_load_policy_returns_original_markdown() -> None:
    state = VisualizationState()

    policy = state.load_policy(PACKAGE_PATH)

    assert policy["source"] == f"{PACKAGE_PATH}/policy.md"
    assert policy["title"] == "Paystub Checks"
    assert policy["content"] == Path(PACKAGE_PATH, "policy.md").read_text(
        encoding="utf-8"
    )


def test_lists_execution_inputs_for_one_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    input_root = tmp_path / "input"
    policy_root = input_root / "policy_a"
    (policy_root / "execution_b").mkdir(parents=True)
    (policy_root / "execution_a").mkdir()
    (policy_root / "notes.txt").write_text("ignored", encoding="utf-8")
    monkeypatch.setattr(server_module, "INPUT_SEARCH_ROOT", input_root)

    packages = VisualizationState().list_input_packages("policy_a")

    assert packages == [
        {
            "path": "input/policy_a/execution_a",
            "name": "execution_a",
            "policy_id": "policy_a",
        },
        {
            "path": "input/policy_a/execution_b",
            "name": "execution_b",
            "policy_id": "policy_a",
        },
    ]


def test_resolves_input_only_below_matching_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    input_root = tmp_path / "input"
    selected = input_root / "policy_a" / "execution_001"
    selected.mkdir(parents=True)
    (input_root / "policy_b" / "execution_001").mkdir(parents=True)
    monkeypatch.setattr(server_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(server_module, "INPUT_SEARCH_ROOT", input_root)
    state = VisualizationState()

    assert state._resolve_input_package(
        "input/policy_a/execution_001",
        "policy_a",
    ) == selected
    with pytest.raises(APIError) as error:
        state._resolve_input_package(
            "input/policy_b/execution_001",
            "policy_a",
        )

    assert error.value.status == HTTPStatus.BAD_REQUEST


def test_imports_browser_folder_below_configured_input_root(
    tmp_path: Path,
) -> None:
    input_root = tmp_path / "reusable-inputs"
    state = VisualizationState(input_root=input_root)

    imported = state.import_input_package(
        PACKAGE_PATH,
        "paystub-example",
        [
            {
                "path": "documents/paystub.txt",
                "content_base64": base64.b64encode(b"sample paystub").decode(),
            }
        ],
    )

    assert imported == {
        "path": f"input/{POLICY_ID}/paystub-example",
        "name": "paystub-example",
        "policy_id": POLICY_ID,
    }
    assert (
        input_root
        / POLICY_ID
        / "paystub-example"
        / "documents"
        / "paystub.txt"
    ).read_bytes() == b"sample paystub"
    assert state._resolve_input_package(
        imported["path"],
        POLICY_ID,
    ) == input_root / POLICY_ID / "paystub-example"


def test_import_rejects_files_outside_selected_folder(tmp_path: Path) -> None:
    state = VisualizationState(input_root=tmp_path / "inputs")

    with pytest.raises(APIError) as error:
        state.import_input_package(
            PACKAGE_PATH,
            "unsafe-example",
            [
                {
                    "path": "../outside.txt",
                    "content_base64": base64.b64encode(b"unsafe").decode(),
                }
            ],
        )

    assert error.value.status == HTTPStatus.BAD_REQUEST
    assert not (tmp_path / "outside.txt").exists()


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
    assert str(client_arguments["verify"]).endswith("corp-ca-bundle.pem")
    assert result["status"] == "ready"
    assert "test-secret" not in str(result)


def test_simulation_exposes_node_transitions_and_finalized_history() -> None:
    state = VisualizationState(simulation_delay=0)

    state.start_execution(
        package_text=PACKAGE_PATH,
        user_request="Evaluate this paystub request.",
        mode="simulate",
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


def test_execution_usage_sums_nodes_hooks_and_current_attempt() -> None:
    finalized = {
        "usage": {
            "input_tokens": 100,
            "output_tokens": 20,
            "cache_read_tokens": 40,
            "cache_write_tokens": 10,
            "model_latency_ms": 125,
        }
    }
    current = {
        "input_tokens": 50,
        "output_tokens": 5,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "model_latency_ms": 75,
    }
    hook = {
        "usage": {
            "input_tokens": 25,
            "output_tokens": 10,
            "cache_read_tokens": 5,
            "cache_write_tokens": 0,
            "model_latency_ms": 50,
        }
    }

    assert server_module._aggregate_usage([finalized, hook], current) == {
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
        request_path = request_directory / "request.json"
        request_record: dict[str, object] = {}
        request_documents: tuple[object, ...] = ()
        root = tmp_path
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
            self.model_id = arguments["model_id"]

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
    monkeypatch.setattr(
        server_module,
        "ChatBedrockConverse",
        lambda **arguments: arguments,
    )
    monkeypatch.setattr(
        BedrockCredentials,
        "create_session",
        lambda _: object(),
    )
    state = VisualizationState(simulation_delay=0)

    state.start_execution(
        package_text=PACKAGE_PATH,
        user_request="Evaluate this paystub request.",
        mode="live",
        agents={"executor": "session-executor-model"},
        attachments=[
            {
                "name": "paystub.png",
                "media_type": "image/png",
                "content_base64": base64.b64encode(b"image-bytes").decode(),
            }
        ],
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)

    configured = executor_arguments[0]
    assert configured["model_id"] == "session-executor-model"
    assert isinstance(configured["checkpointer"], InMemorySaver)
    assert set(coordinator_arguments) == {
        "workspace",
        "executor",
        "hook",
    }
    assert coordinator_arguments["workspace"] is configured["workspace"]
    assert isinstance(coordinator_arguments["executor"], FakeExecutor)
    assert coordinator_arguments["hook"].model_id == (
        "global.anthropic.claude-sonnet-5"
    )
    assert state.execution_snapshot()["status"] == "completed"
    assert "user_input_sources" not in configured
    assert state.current.request_documents[0].value == b"image-bytes"
    assert not (request_directory / "files").exists()
    saved = (request_directory / "request.json").read_text(
        encoding="utf-8"
    )
    assert "image-bytes" not in saved
    assert json.loads(saved)["documents"][0]["name"] == "paystub.png"

    state.start_execution(
        package_text=PACKAGE_PATH,
        user_request="Run a second isolated execution.",
        mode="live",
        agents={"executor": "session-executor-model"},
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)
    assert len(executor_arguments) == 2
    assert executor_arguments[0]["checkpointer"] is not (
        executor_arguments[1]["checkpointer"]
    )


def test_operator_message_is_retained_for_the_active_console_run() -> None:
    state = VisualizationState(simulation_delay=0)
    state.start_execution(
        package_text=PACKAGE_PATH,
        user_request="Initial user request.",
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


def test_operator_attachment_is_retained_only_in_session_memory(
    tmp_path: Path,
) -> None:
    state = VisualizationState(simulation_delay=0)
    state.start_execution(
        package_text=PACKAGE_PATH,
        user_request="Initial user request.",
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
            "retain_documents": False,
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
    assert snapshot["messages"][-1]["attachments"] == [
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


def test_user_input_manifest_references_external_paths(
    tmp_path: Path,
) -> None:
    external = tmp_path / "outside.md"
    external.write_text("external evidence", encoding="utf-8")
    package = tmp_path / "case_001"
    package.mkdir()
    (package / "user_input.json").write_text(
        json.dumps(
            {
                "sources": [
                    {"path": str(external)},
                ]
            }
        ),
        encoding="utf-8",
    )

    sources = server_module._manifest_sources(package)

    assert sources[0].value == external


def test_user_input_manifest_rejects_remote_urls(tmp_path: Path) -> None:
    package = tmp_path / "case_001"
    package.mkdir()
    (package / "user_input.json").write_text(
        json.dumps({"sources": [{"url": "https://example.com/evidence.json"}]}),
        encoding="utf-8",
    )

    with pytest.raises(APIError, match="no longer supported"):
        server_module._manifest_sources(package)


def test_request_attachment_rejects_unsafe_filename() -> None:
    state = VisualizationState(simulation_delay=0)

    with pytest.raises(APIError) as error:
        state.start_execution(
            package_text=PACKAGE_PATH,
            user_request="Inspect the attachment.",
            mode="simulate",
            attachments=[
                {
                    "name": "../secret.txt",
                    "content_base64": base64.b64encode(b"unsafe").decode(),
                }
            ],
        )

    assert error.value.status == HTTPStatus.BAD_REQUEST


def test_package_resolution_rejects_paths_outside_project() -> None:
    state = VisualizationState()

    with pytest.raises(APIError) as error:
        state.load_graph("../outside")

    assert error.value.status == HTTPStatus.BAD_REQUEST
