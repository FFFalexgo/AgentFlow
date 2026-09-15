import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)

import executor.cli as cli_module
from aws.settings import AWSSettings
from executor.node_executor import NodeExecutor
from executor.cli import main
from tests.executor.runtime_helpers import create_workspace, node, write_package


def test_validate_command_reports_package_identity(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    package = write_package(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={},
    )
    exit_code = main(["validate", str(package)])

    assert exit_code == 0
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "valid"
    assert output["graph_id"] == "runtime_test_graph"
    assert output["policy_id"] == "runtime_test_policy"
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
        cli_module,
        "create_bedrock_client",
        lambda _: object(),
    )
    monkeypatch.setattr(
        cli_module,
        "load_bedrock_model_ids",
        lambda: {"executor": "test-model-id"},
    )
    monkeypatch.setattr(
        cli_module,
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
                "evidence_refs": ["/resources/case.txt"],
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


def test_init_and_aws_check_commands_emit_deterministic_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request_file = tmp_path / "case.md"
    request_file.write_text("Evidence.\n", encoding="utf-8")
    runtime_root = tmp_path / "runtime"
    package = write_package(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    monkeypatch.setattr(
        cli_module,
        "load_bedrock_model_ids",
        lambda: {"executor": "test-model"},
    )
    monkeypatch.setattr(
        cli_module,
        "load_aws_settings",
        lambda: AWSSettings(bedrock_runtime_region="us-east-1"),
    )

    class Client:
        def converse(self, **_: Any) -> dict[str, Any]:
            return {
                "usage": {
                    "inputTokens": 4,
                    "outputTokens": 1,
                    "totalTokens": 5,
                },
                "ResponseMetadata": {"RequestId": "not-returned"},
            }

    monkeypatch.setattr(
        cli_module,
        "create_bedrock_client",
        lambda _: Client(),
    )

    assert main(
        [
            "init",
            "--policy-package",
            str(package),
            "--request-text",
            "Review this case.",
            "--request-file",
            str(request_file),
            "--retain-documents",
            "--workspace-store-root",
            str(runtime_root),
        ]
    ) == 0
    initialized = json.loads(capsys.readouterr().out)
    assert initialized["status"] == "initialized"
    assert initialized["execution_id"].startswith("exec_")
    assert Path(initialized["workspace"]).is_dir()

    assert main(["aws-check"]) == 0
    diagnostic = json.loads(capsys.readouterr().out)
    assert diagnostic["client_constructed"] is True
    assert diagnostic["connectivity"] == "not_checked"
    assert diagnostic["live"] is False

    assert main(["aws-check", "--live"]) == 0
    live = json.loads(capsys.readouterr().out)
    assert live["connectivity"] == "verified_by_converse"
    assert live["usage"] == {
        "inputTokens": 4,
        "outputTokens": 1,
        "totalTokens": 5,
    }
    assert "ResponseMetadata" not in live


def test_init_without_retention_persists_source_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request_file = tmp_path / "case.md"
    request_file.write_text("Evidence.\n", encoding="utf-8")
    package = write_package(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    monkeypatch.setattr(
        cli_module,
        "load_bedrock_model_ids",
        lambda: {"executor": "test-model"},
    )

    exit_code = main(
        [
            "init",
            "--policy-package",
            str(package),
            "--request-text",
            "test",
            "--request-file",
            str(request_file),
            "--workspace-store-root",
            str(tmp_path / "workspaces"),
        ]
    )

    assert exit_code == 0
    output = json.loads(capsys.readouterr().out)
    workspace_root = Path(output["workspace"])
    request_record = json.loads(
        (workspace_root / "request" / "request.json").read_text(encoding="utf-8")
    )
    assert request_record["retain_documents"] is False
    assert request_record["documents"][0]["source_path"] == str(request_file)
