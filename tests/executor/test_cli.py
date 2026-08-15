import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)

import executor.cli as cli_module
from aws_provider.settings import AWSSettings
from executor.agent.deepagent import NodeExecutor
from executor.cli import main
from tests.executor.runtime_helpers import create_workspace, node

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub" / "package"


def test_validate_command_reports_package_identity(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = main(["validate", str(POLICY_PACKAGE)])

    assert exit_code == 0
    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "valid"
    assert output["graph_id"] == "dlmlfraud_124_paystub"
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
        cli_module,
        "create_bedrock_client",
        lambda _: object(),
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
        assert self.record_model_calls is True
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
        "--provider",
        "aws",
        "--record-model-calls",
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

    assert main(
        [
            "inspect",
            str(workspace.root),
            "--policy-package",
            str(package),
        ]
    ) == 0
    history = json.loads(capsys.readouterr().out)
    assert history["history_metadata"]["execution_id"] == (
        workspace.execution_id
    )
    assert len(history["entries"]) == 1
    assert history["entries"][0]["node_id"] == "process"
    assert history["entries"][0]["status"] == "completed"


def test_configured_codex_provider_does_not_construct_bedrock_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = FakeMessagesListChatModel(responses=[])
    model_arguments: list[dict[str, Any]] = []

    def fake_codex_model(**kwargs: Any) -> FakeMessagesListChatModel:
        model_arguments.append(kwargs)
        return model

    monkeypatch.setattr(
        cli_module,
        "CodexAppServerChatModel",
        fake_codex_model,
    )
    monkeypatch.setattr(
        cli_module,
        "create_bedrock_client",
        lambda _: pytest.fail("Bedrock must not be constructed."),
    )
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    coordinator = cli_module._coordinator(workspace)
    configured = cli_module.load_agent_model_settings().agents["executor"]
    configured_hook = cli_module.load_agent_model_settings().agents["hook"]
    expected_model = configured.model_for("codex")
    expected_reasoning = configured.reasoning_for("codex")

    assert coordinator.executor.model is model
    assert coordinator.hook.model is model
    assert coordinator.executor.model_id == expected_model
    assert model_arguments == [
        {
            "model": expected_model,
            "reasoning_effort": expected_reasoning,
        },
        {
            "model": configured_hook.model_for("codex"),
            "reasoning_effort": configured_hook.reasoning_for("codex"),
        },
    ]


def test_coordinator_rejects_unknown_provider(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    with pytest.raises(ValueError, match="Unsupported model provider"):
        cli_module._coordinator(workspace, "unknown")


def test_init_and_aws_check_commands_emit_deterministic_json(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request_file = tmp_path / "case.md"
    request_file.write_text("Evidence.\n", encoding="utf-8")
    runtime_root = tmp_path / "runtime"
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
            str(POLICY_PACKAGE),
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


def test_init_requires_retention_for_request_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    request_file = tmp_path / "case.md"
    request_file.write_text("Evidence.\n", encoding="utf-8")

    exit_code = main(
        [
            "init",
            "--policy-package",
            str(POLICY_PACKAGE),
            "--request-file",
            str(request_file),
        ]
    )

    assert exit_code == 1
    assert "requires --retain-documents" in capsys.readouterr().err
