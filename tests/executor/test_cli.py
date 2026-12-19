import json
from pathlib import Path
from typing import Any
from contextlib import contextmanager

import pytest
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)

import executor.cli as cli_module
from provider import ModelHandle, ModelMetadata, ModelSelection
from executor.node import NodeExecutor
from executor.cli import main
from tests.executor.runtime_helpers import create_workspace, node, write_package


@pytest.fixture(autouse=True)
def cli_provider(monkeypatch):
    class Session:
        provenance = {"profiles": {}}

        def default(self, role):
            return ModelSelection(role, "default")

        def select(self, role, model_id, alias=None):
            return ModelSelection(model_id, alias or "default")

        def resolve(self, selection, *, scope):
            return ModelHandle(
                FakeMessagesListChatModel(responses=[]),
                ModelMetadata(alias=selection.alias, model_id=f"test-{selection.model}", provider="bedrock", parameters={}, region=None),
            )

    class Provider:
        def default(self, role):
            return ModelSelection(role, "default")

        def validate(self, selections):
            pass

        @contextmanager
        def open(self):
            yield Session()

    monkeypatch.setattr(cli_module, "ModelProvider", Provider)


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
        handle: ModelHandle,
        messages: Any,
    ) -> dict[str, Any]:
        return {
            "structured_response": {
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

    direct_run_root = tmp_path / "direct-run-workspaces"
    assert main(
        [
            "direct-run",
            "--policy-package",
            str(package),
            "--request-text",
            "Run this directly.",
            "--workspace-store-root",
            str(direct_run_root),
        ]
    ) == 0
    captured = capsys.readouterr()
    decoder = json.JSONDecoder()
    direct_run_outputs = []
    offset = 0
    while offset < len(captured.out):
        output, offset = decoder.raw_decode(captured.out, offset)
        direct_run_outputs.append(output)
        while offset < len(captured.out) and captured.out[offset].isspace():
            offset += 1

    assert direct_run_outputs[0]["command"] == "init"
    assert direct_run_outputs[0]["status"] == "initialized"
    assert direct_run_outputs[1]["command"] == "direct-run"
    assert direct_run_outputs[1]["status"] == "completed"
    assert direct_run_outputs[0]["workspace"] == direct_run_outputs[1]["workspace"]
    assert captured.err == ""
    assert Path(direct_run_outputs[0]["workspace"]).is_dir()


def test_init_command_emits_deterministic_json(
    tmp_path: Path,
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
    assert main(
        [
            "init",
            "--policy-package",
            str(package),
            "--request-text",
            "Review this case.",
            "--request-file",
            str(request_file),
            "--copy-user-docs",
            "--workspace-store-root",
            str(runtime_root),
        ]
    ) == 0
    initialized = json.loads(capsys.readouterr().out)
    assert initialized["status"] == "initialized"
    assert initialized["execution_id"].startswith("exec_")
    workspace_root = Path(initialized["workspace"])
    assert workspace_root.is_dir()
    assert (workspace_root / "request" / "files" / "case.md").read_text(
        encoding="utf-8"
    ) == "Evidence.\n"


def test_init_with_no_copy_persists_source_paths(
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
        (workspace_root / "file-manifest.json").read_text(encoding="utf-8")
    )["request"]
    assert request_record["copy_user_docs"] is False
    assert request_record["documents"][0]["source_path"] == str(request_file)
