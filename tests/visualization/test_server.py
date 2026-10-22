import base64
import json
import shutil
from http import HTTPStatus
from pathlib import Path
from threading import Thread
from urllib.request import urlopen

import pytest
import visualization.server as server_module
from langgraph.checkpoint.memory import InMemorySaver

from executor.validation import (
    GraphValidationError,
    OverlayValidationError,
    canonical_graph_hash,
)
from visualization.server import (
    APIError,
    BedrockCredentials,
    VisualizationState,
    create_server,
)

PACKAGE_PATH = "fixtures/dlmlfraud_124_paystub_test/package"


@pytest.fixture(autouse=True)
def fixture_package_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        server_module,
        "GRAPH_SEARCH_ROOTS",
        (server_module.PROJECT_ROOT / "fixtures",),
    )


def run_request(
    text: str,
    documents: list[dict[str, str]] | None = None,
) -> dict[str, object]:
    return {
        "text": text,
        "copy_user_docs": False,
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
        "CPP.csv",
        "CPP2.csv",
        "EI.csv",
        "QPP.csv",
        "QPP2.csv",
        "minimum_income_threshold.csv",
    ]
    assert document["overlay"]["hooks"] == {
        "pre_run": {
            "hook_class": "hooks/paystub_hooks.py:IngestPaystub",
            "max_attempts": 3,
        },
        "post_run": {
            "hook_class": "hooks/paystub_hooks.py:SummarizeRun",
            "max_attempts": 3,
        },
    }


def test_load_policy_returns_original_markdown() -> None:
    state = VisualizationState()

    policy = state.load_policy(PACKAGE_PATH)

    assert policy["source"] == f"{PACKAGE_PATH}/policy.md"
    assert policy["title"] == "Paystub Checks (Implemented)"
    assert policy["content"] == Path(PACKAGE_PATH, "policy.md").read_text(
        encoding="utf-8"
    )


@pytest.fixture
def converging_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    package = tmp_path / "graph" / "demo" / "package"
    shutil.copytree(server_module.PROJECT_ROOT / PACKAGE_PATH, package)
    graph_path = package / "graph.json"
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    graph["entry_nodes"] = [
        "base_pay_check", "current_gross_pay_check", "ytd_gross_pay_check"
    ]
    for node_id in graph["entry_nodes"]:
        graph["nodes"][node_id]["next"] = ["current_total_deductions_check"]
    graph_path.write_text(json.dumps(graph), encoding="utf-8")
    overlay_path = package / "overlay.json"
    overlay = json.loads(overlay_path.read_text(encoding="utf-8"))
    overlay["overlay_metadata"]["target_graph"]["graph_hash"] = (
        canonical_graph_hash(graph)
    )
    overlay_path.write_text(json.dumps(overlay), encoding="utf-8")
    monkeypatch.setattr(server_module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(server_module, "GRAPH_SEARCH_ROOTS", (tmp_path / "graph",))
    return package


def test_converging_entry_paths_can_be_discovered_and_viewed(
    converging_package: Path,
) -> None:
    state = VisualizationState()
    packages = state.list_packages()

    assert [package["path"] for package in packages] == ["graph/demo/package"]
    graph = state.load_graph("graph/demo/package")
    assert len(graph["entry_nodes"]) == 3
    for node_id in graph["entry_nodes"]:
        assert graph["nodes"][node_id]["next"] == ["current_total_deductions_check"]
    assert state.load_policy("graph/demo/package")["content"] == (
        converging_package / "policy.md"
    ).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("target", "issue_code"),
    [
        ("missing_node", "route_target_missing"),
        ("current_total_deductions_check", "cycle_detected"),
    ],
)
def test_display_still_rejects_invalid_topology(
    converging_package: Path, target: str, issue_code: str,
) -> None:
    graph_path = converging_package / "graph.json"
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    graph["nodes"]["current_total_deductions_check"]["next"] = [target]
    graph_path.write_text(json.dumps(graph), encoding="utf-8")
    state = VisualizationState()

    with pytest.raises(GraphValidationError) as raised:
        state.load_graph("graph/demo/package")

    assert issue_code in {issue.code for issue in raised.value.issues}
    assert state.list_packages() == []


def test_display_still_rejects_mismatched_overlay(
    converging_package: Path,
) -> None:
    graph_path = converging_package / "graph.json"
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    graph["nodes"]["base_pay_check"]["title"] = "Changed graph"
    graph_path.write_text(json.dumps(graph), encoding="utf-8")

    with pytest.raises(OverlayValidationError, match="overlay_graph_hash_mismatch"):
        VisualizationState().load_graph("graph/demo/package")


@pytest.mark.parametrize("mode", ["simulate", "live"])
def test_converging_entry_paths_still_require_executor_support(
    converging_package: Path, mode: str,
) -> None:
    with pytest.raises(
        GraphValidationError, match="cross_entry_convergence_unsupported"
    ):
        VisualizationState().start_execution(
            package_text="graph/demo/package",
            request_payload=run_request("Demo graph."),
            mode=mode,
        )


@pytest.mark.parametrize("mode", ["simulate", "live"])
def test_fan_out_can_be_viewed_but_still_requires_executor_support(
    converging_package: Path, mode: str,
) -> None:
    graph_path = converging_package / "graph.json"
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    graph["entry_nodes"] = ["base_pay_check"]
    successors = ["current_gross_pay_check", "ytd_gross_pay_check"]
    graph["nodes"]["base_pay_check"]["next"] = successors
    graph_path.write_text(json.dumps(graph), encoding="utf-8")
    overlay_path = converging_package / "overlay.json"
    overlay = json.loads(overlay_path.read_text(encoding="utf-8"))
    overlay["overlay_metadata"]["target_graph"]["graph_hash"] = (
        canonical_graph_hash(graph)
    )
    overlay_path.write_text(json.dumps(overlay), encoding="utf-8")
    state = VisualizationState()

    assert state.list_packages()[0]["path"] == "graph/demo/package"
    displayed = state.load_graph("graph/demo/package")
    assert displayed["nodes"]["base_pay_check"]["next"] == successors
    for node_id in successors:
        assert displayed["nodes"][node_id]["next"] == [
            "current_total_deductions_check"
        ]
    with pytest.raises(GraphValidationError, match="fan_out_unsupported"):
        state.start_execution(
            package_text="graph/demo/package",
            request_payload=run_request("Demo graph."),
            mode=mode,
        )


def test_policy_highlights_are_display_annotations(converging_package: Path) -> None:
    graph_path = converging_package / "graph.json"
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    source_id = next(iter(graph["policy_sources"]))
    highlights = [{"source_id": source_id, "start_line": 1, "end_line": 3}]
    graph["nodes"]["base_pay_check"]["policy_highlights"] = highlights
    graph_path.write_text(json.dumps(graph), encoding="utf-8")

    state = VisualizationState()
    displayed = state.load_graph("graph/demo/package")

    assert displayed["nodes"]["base_pay_check"]["policy_highlights"] == highlights
    assert state.load_policy("graph/demo/package")["source_id"] == source_id
    assert state.list_packages()[0]["path"] == "graph/demo/package"


def test_demo_nodes_link_to_original_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    root = server_module.PROJECT_ROOT
    monkeypatch.setattr(server_module, "GRAPH_SEARCH_ROOTS", (root / "graph",))
    state = VisualizationState()
    graph = state.load_graph("graph/paystub_demo/package")
    policy = state.load_policy("graph/paystub_demo/package")
    lines = policy["content"].splitlines()
    original = root / "benchmark/graph/paystub/package/policy.md"

    assert policy["content"] == original.read_text(encoding="utf-8")
    source_lines = {
        source_id: state.load_policy("graph/paystub_demo/package", source_id)["content"].splitlines()
        for source_id in graph["policy_sources"]
    }
    for node in graph["nodes"].values():
        assert node["policy_highlights"], node["title"]
        for span in node["policy_highlights"]:
            assert span["source_id"] in source_lines
            source = source_lines[span["source_id"]]
            assert 1 <= span["start_line"] <= span["end_line"] <= len(source)
            assert any(source[span["start_line"] - 1:span["end_line"]])

    for node_id, expected_text in {
        "ytd_net_pay_decide": "Rule: YTD_Net_Pay",
        "expected_fields_check": "Rule: Expected_Fields",
        "numerical_fields_check": "Rule: Numerical_Fields",
        "ei_check_current_nonzero_b1": "Current EI is non-zero",
        "ei_check_current_and_ytd_zero_b2": "No EI ever recorded",
        "ei_check_current_zero_and_ytd_nonzero_b3": "Year-to-date compared against cap",
    }.items():
        span = graph["nodes"][node_id]["policy_highlights"][0]
        passage = lines[span["start_line"] - 1:span["end_line"]]
        assert any(expected_text in line for line in passage)
    no_pension = graph["nodes"]["cpp_check_no_pension_row_b1"]
    assert no_pension["policy_highlights"][0]["note"]


def test_demo_extraction_precedes_parallel_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    root = server_module.PROJECT_ROOT
    monkeypatch.setattr(server_module, "GRAPH_SEARCH_ROOTS", (root / "graph",))
    state = VisualizationState()
    graph = state.load_graph("graph/paystub_demo/package")
    extraction = graph["nodes"]["document_ai_extraction"]

    assert graph["entry_nodes"] == ["document_ai_extraction"]
    assert extraction["category"] == "observe"
    assert extraction["next"] == [
        "current_base_pay_check", "current_gross_pay_check", "ytd_gross_pay_check",
    ]
    assert len(graph["nodes"]) == 24
    for node_id in extraction["next"]:
        assert graph["nodes"][node_id]["next"] == ["current_total_deductions_decide"]
    preparation = state.load_policy("graph/paystub_demo/package", "demo_preparation")
    assert preparation["source"].endswith("/preparation.md")
    assert "masked paystub" in preparation["content"]
    assert "preparation step added for the demo" in preparation["content"]
    assert state.load_policy("graph/paystub_demo/package")["source_id"] == "policy"


@pytest.mark.parametrize("source_id", ["missing", "../policy.md", ["policy"]])
def test_policy_source_must_be_declared(source_id: object) -> None:
    with pytest.raises(APIError, match="policy source was not found"):
        VisualizationState().load_policy(PACKAGE_PATH, source_id)


def test_bootstrap_omits_legacy_input_catalog() -> None:
    bootstrap = VisualizationState().bootstrap()

    assert "input_packages" not in bootstrap


def test_bootstrap_exposes_aws_configuration() -> None:
    bootstrap = VisualizationState().bootstrap()

    assert bootstrap["provider"] == "aws"
    assert set(bootstrap["providerAgents"]) == {"aws"}
    assert bootstrap["agents"] == bootstrap["providerAgents"]["aws"]
    assert set(bootstrap["agents"]) == {"executor", "hook"}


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
        "create_bedrock_model",
        lambda **arguments: arguments,
    )
    monkeypatch.setattr(
        BedrockCredentials,
        "create_session",
        lambda _: object(),
    )
    monkeypatch.setattr(
        server_module,
        "load_bedrock_model_ids",
        lambda: {
            "executor": "configured-executor-model",
            "hook": "configured-hook-model",
        },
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
    assert isinstance(configured["checkpointer"], InMemorySaver)
    assert set(coordinator_arguments) == {
        "workspace",
        "node_executor",
        "hook_executor",
    }
    assert coordinator_arguments["workspace"] is configured["workspace"]
    assert isinstance(coordinator_arguments["node_executor"], FakeExecutor)
    assert coordinator_arguments["hook_executor"].model_id == (
        "configured-hook-model"
    )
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
