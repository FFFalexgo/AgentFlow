import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)

import executor.runtime as runtime_module
from executor.agent.deepagent import NodeExecutor
from executor.cli import main
from tests.executor.runtime_helpers import create_workspace, node

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub"


def test_validate_command_reports_package_identity(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(["validate", str(POLICY_PACKAGE)])

    assert exit_code == 0
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "valid"
    assert output["graph_id"] == "paystub_checks"
    assert output["policy_id"] == "dlmlfraud_124_paystub"
    assert output["overlay"] is True


def test_validate_command_reports_invalid_package(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(["validate", str(tmp_path)])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert "missing graph.json" in captured.err


def test_run_resume_and_inspect_commands_are_deterministic(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(
        runtime_module,
        "create_bedrock_client",
        lambda _: object(),
    )
    monkeypatch.setattr(
        runtime_module,
        "load_bedrock_model_ids",
        lambda: {"executor": "test-model-id"},
    )
    monkeypatch.setattr(
        runtime_module,
        "ChatBedrockConverse",
        lambda **_: FakeMessagesListChatModel(responses=[]),
    )
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    def fake_attempt(
        self: NodeExecutor,
        *,
        node: Any,
        attempt: int,
        messages: Any,
    ) -> dict[str, Any]:
        return {
            "structured_response": {
                "summary": "Completed from deterministic CLI evidence.",
                "evidence_refs": ["inputs/case.txt"],
            }
        }

    monkeypatch.setattr(NodeExecutor, "run_attempt", fake_attempt)
    common = [
        str(workspace.root),
        "--policy-package",
        str(package),
    ]

    assert main(["run", *common]) == 0
    run_output = json.loads(capsys.readouterr().out)
    assert run_output["command"] == "run"
    assert run_output["status"] == "completed"
    assert run_output["execution_id"] == workspace.execution_id

    assert main(["resume", *common]) == 0
    resume_output = json.loads(capsys.readouterr().out)
    assert resume_output["command"] == "resume"
    assert resume_output["status"] == "completed"

    assert main(["inspect", *common]) == 0
    history = json.loads(capsys.readouterr().out)
    assert history["history_metadata"]["execution_id"] == (
        workspace.execution_id
    )
    assert len(history["entries"]) == 1
    assert history["entries"][0]["node_id"] == "process"
    assert history["entries"][0]["status"] == "completed"


def test_workspace_command_rejects_invalid_skill_source(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    exit_code = main(
        [
            "inspect",
            str(workspace.root),
            "--policy-package",
            str(package),
            "--skill-source",
            "invalid",
        ]
    )

    assert exit_code == 1
    assert "REF=PATH" in capsys.readouterr().err
