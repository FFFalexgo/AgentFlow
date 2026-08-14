import base64
import json
from http import HTTPStatus
from pathlib import Path
from threading import Thread
from types import SimpleNamespace
from urllib.request import urlopen

import pytest
import visualization.server as server_module
from langgraph.checkpoint.memory import InMemorySaver

from visualization.server import (
    APIError,
    BedrockCredentials,
    VisualizationState,
    create_server,
)

PACKAGE_PATH = "fixtures/paystub/package"


@pytest.fixture(autouse=True)
def fixture_package_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        server_module,
        "GRAPH_SEARCH_ROOT",
        server_module.PROJECT_ROOT / "fixtures",
    )


def run_request(
    text: str,
    documents: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return {
        "text": text,
        "retain_documents": False,
        "documents": documents or [],
    }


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

    assert document["graph_metadata"]["graph_id"] == (
        "dlmlfraud_124_paystub"
    )
    assert document["package"]["path"] == PACKAGE_PATH
    assert document["package"]["has_overlay"] is True
    assert [item["path"] for item in document["package"]["resources"]] == [
        "EI.csv"
    ]
    assert document["overlay"]["hooks"] == {
        "pre_run": "hooks/paystub_ingest.py:PreRunHook"
    }


def test_load_policy_returns_original_markdown() -> None:
    state = VisualizationState()

    policy = state.load_policy(PACKAGE_PATH)

    assert policy["source"] == f"{PACKAGE_PATH}/policy.md"
    assert policy["title"] == "Paystub Checks (Implemented)"
    assert policy["content"] == Path(PACKAGE_PATH, "policy.md").read_text(
        encoding="utf-8"
    )


def test_bootstrap_omits_legacy_input_catalog() -> None:
    bootstrap = VisualizationState().bootstrap()

    assert "input_packages" not in bootstrap


def test_bootstrap_exposes_all_provider_configurations() -> None:
    bootstrap = VisualizationState().bootstrap()

    assert bootstrap["provider"] in {"aws", "codex", "openrouter"}
    assert set(bootstrap["providerAgents"]) == {"aws", "codex", "openrouter"}
    assert bootstrap["agents"] == bootstrap["providerAgents"][bootstrap["provider"]]
    assert set(bootstrap["agents"]) == {"executor", "hook"}


def test_openrouter_check_accepts_session_or_environment_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeResponse:
        def __init__(self, document: object) -> None:
            self.document = document

        def __enter__(self) -> "FakeResponse":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self, _: int) -> bytes:
            return json.dumps(self.document).encode()

    requested_urls: list[str] = []

    def fake_urlopen(request: object, **_: object) -> FakeResponse:
        url = request.full_url
        requested_urls.append(url)
        if url == server_module.OPENROUTER_KEY_URL:
            return FakeResponse({"data": {"label": "test-key"}})
        return FakeResponse(
            {
                "data": [
                    {
                        "id": "example/reasoning-model",
                        "name": "Reasoning model",
                        "reasoning": {
                            "supported_efforts": ["high", "low"],
                            "mandatory": True,
                        },
                    },
                    {
                        "id": "example/standard-model",
                        "name": "Standard model",
                    },
                ]
            }
        )

    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(server_module, "load_dotenv", lambda *_, **__: False)
    monkeypatch.setattr(server_module, "urlopen", fake_urlopen)
    state = VisualizationState()

    missing = state.test_provider("openrouter", {})
    configured = state.test_provider(
        "openrouter",
        {"api_key": "session-key"},
    )

    assert missing["status"] == "failed"
    assert configured["status"] == "ready"
    assert configured["provider"] == "openrouter"
    assert configured["error"] is None
    assert requested_urls == [
        server_module.OPENROUTER_KEY_URL,
        server_module.OPENROUTER_MODELS_URL,
    ]
    assert configured["models"][0]["reasoning_efforts"] == ["low", "high"]
    assert configured["models"][1]["reasoning_efforts"] == []


def test_codex_check_returns_models_and_supported_reasoning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeCodex:
        def __enter__(self) -> "FakeCodex":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def account(self) -> SimpleNamespace:
            return SimpleNamespace(account=object())

        def models(self) -> SimpleNamespace:
            return SimpleNamespace(
                data=[
                    SimpleNamespace(
                        model="gpt-test",
                        display_name="GPT Test",
                        supported_reasoning_efforts=[
                            SimpleNamespace(
                                reasoning_effort=SimpleNamespace(value="medium")
                            ),
                            SimpleNamespace(
                                reasoning_effort=SimpleNamespace(value="high")
                            ),
                        ],
                    )
                ]
            )

    monkeypatch.setattr(server_module, "Codex", FakeCodex)

    result = VisualizationState().test_provider("codex", {})

    assert result["status"] == "ready"
    assert result["models"] == [
        {
            "id": "gpt-test",
            "name": "GPT Test",
            "provider": "OpenAI",
            "streaming": True,
            "reasoning_efforts": ["medium", "high"],
        }
    ]


def test_provider_check_rejects_unknown_provider() -> None:
    with pytest.raises(APIError, match="Provider must be one of"):
        VisualizationState().test_provider("unknown", {})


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
        agents={"executor": "session-executor-model"},
        record_model_calls=True,
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)

    configured = executor_arguments[0]
    assert configured["model_id"] == "session-executor-model"
    assert configured["record_model_calls"] is True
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
    assert coordinator_arguments["hook"].record_model_calls is True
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
        agents={"executor": "session-executor-model"},
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)
    assert len(executor_arguments) == 2
    assert executor_arguments[1]["record_model_calls"] is False
    assert executor_arguments[0]["checkpointer"] is not (
        executor_arguments[1]["checkpointer"]
    )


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
    request["retain_documents"] = True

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
