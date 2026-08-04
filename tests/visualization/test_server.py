from http import HTTPStatus
from pathlib import Path

import pytest

from visualization.server import (
    APIError,
    BedrockCredentials,
    VisualizationState,
)


def test_load_graph_returns_validated_package_with_ui_metadata() -> None:
    state = VisualizationState(simulation_delay=0)

    document = state.load_graph("fixtures/paystub")

    assert document["graph_metadata"]["graph_id"] == "paystub_checks"
    assert document["package"]["path"] == "fixtures/paystub"
    assert document["package"]["has_overlay"] is True
    assert document["nodes"]["check_1_1_side_by_side_template"][
        "guidance"
    ]


def test_load_policy_returns_original_markdown() -> None:
    state = VisualizationState()

    policy = state.load_policy("fixtures/paystub")

    assert policy["source"] == "fixtures/paystub/policy.md"
    assert policy["title"] == "Paystub Checks"
    assert policy["content"] == Path("fixtures/paystub/policy.md").read_text(
        encoding="utf-8"
    )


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

    class FakeClient:
        def list_foundation_models(self, **_: str) -> dict[str, list[object]]:
            return {"modelSummaries": []}

    class FakeSession:
        def __init__(self, **arguments: str) -> None:
            captured.update(arguments)

        def client(self, *_: object, **__: object) -> FakeClient:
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
        package_text="fixtures/paystub",
        user_request="Evaluate this paystub request.",
        mode="simulate",
    )
    assert state.current is not None
    assert state.current.thread is not None
    state.current.thread.join(timeout=2)
    snapshot = state.execution_snapshot()

    assert snapshot["status"] == "completed"
    assert snapshot["current_node_id"] is None
    assert snapshot["history"]
    assert all(entry["status"] == "completed" for entry in snapshot["history"])
    assert snapshot["history"][0]["node_id"] == (
        state.current.graph_document["entry_nodes"][0]
    )


def test_operator_message_is_retained_for_the_active_console_run() -> None:
    state = VisualizationState(simulation_delay=0)
    state.start_execution(
        package_text="fixtures/paystub",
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


def test_package_resolution_rejects_paths_outside_project() -> None:
    state = VisualizationState()

    with pytest.raises(APIError) as error:
        state.load_graph("../outside")

    assert error.value.status == HTTPStatus.BAD_REQUEST
