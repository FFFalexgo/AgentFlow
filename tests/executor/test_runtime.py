import json
from pathlib import Path
from typing import Any, get_args

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langgraph.checkpoint.memory import InMemorySaver

from executor.runtime import (
    ExecutionStatus,
    create_coordinator,
)
from executor.settings import TrackingSettings
from tests.executor.runtime_helpers import (
    ScriptedRunner,
    control,
    coordinator,
    create_workspace,
    node,
)


def test_execution_status_has_one_minimal_mutually_exclusive_vocabulary() -> None:
    assert set(get_args(ExecutionStatus)) == {
        "completed",
        "failed",
        "blocked",
        "needs_review",
    }


def test_coordinator_routes_categories_and_entries_in_declared_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["observe_a", "observe_b"],
        nodes={
            "observe_a": node("observe", next_nodes=["process_a"]),
            "process_a": node("process", next_nodes=["decide_a"]),
            "decide_a": node(
                "decide",
                branches={"passed": [], "failed": []},
            ),
            "observe_b": node("observe"),
        },
    )
    runner = ScriptedRunner(
        {
            "observe_a": [
                {"summary": "Observed A.", "evidence_refs": ["/resources/a"]}
            ],
            "process_a": [{"summary": "Processed A."}],
            "decide_a": [
                {
                    "summary": "Business check failed.",
                    "outcome": "failed",
                    "evidence_refs": ["/resources/a"],
                }
            ],
            "observe_b": [
                {"summary": "Observed B.", "evidence_refs": ["/resources/b"]}
            ],
        }
    )

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "completed"
    assert runner.calls == [
        ("observe_a", 1),
        ("process_a", 1),
        ("decide_a", 1),
        ("observe_b", 1),
    ]
    history = workspace.history.entries
    assert [entry["status"] for entry in history] == ["completed"] * 4
    assert history[2]["result"]["outcome"] == "failed"
    assert history[2]["next_nodes"] == []
    assert not (workspace.root / "checkpoint.json").exists()


def test_coordinator_persists_node_attempt_usage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )
    execution.executor.current_usage = {
        "input_tokens": 100,
        "output_tokens": 20,
        "cache_read_tokens": 40,
        "cache_write_tokens": 0,
        "model_latency_ms": 125,
        "call_latency_ms": 140,
    }

    assert execution.run() == "completed"
    assert workspace.history.entries[0]["usage"] == (
        execution.executor.current_usage
    )


def test_step_runs_one_node_attempt_at_a_time(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["observe_a"],
        nodes={
            "observe_a": node("observe", next_nodes=["process_a"]),
            "process_a": node("process"),
        },
    )
    runner = ScriptedRunner(
        {
            "observe_a": [
                {"summary": "Observed A.", "evidence_refs": ["input://a"]}
            ],
            "process_a": [{"summary": "Processed A."}],
        }
    )
    execution = coordinator(workspace, runner, monkeypatch)

    assert execution.step() is None
    assert runner.calls == [("observe_a", 1)]
    assert len(workspace.history.entries) == 1

    assert execution.step() is None
    assert runner.calls == [("observe_a", 1), ("process_a", 1)]
    assert len(workspace.history.entries) == 2

    assert execution.step() == "completed"
    assert runner.calls == [("observe_a", 1), ("process_a", 1)]


def test_coordinator_records_inline_trajectory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    conversation = [
        {"type": "human", "content": "Process the supplied evidence."},
        {"type": "ai", "content": "Done."},
    ]

    class _RunnerWithMessages:
        def run_attempt(self, *, node: Any, attempt: int, messages: Any) -> Any:
            return {
                "structured_response": {"summary": "Done."},
                "messages": conversation,
            }

    execution = coordinator(workspace, _RunnerWithMessages(), monkeypatch)

    assert execution.run() == "completed"
    history = json.loads(workspace.history_path.read_text(encoding="utf-8"))
    trajectory = history["entries"][0]["trajectory"]
    assert trajectory == workspace.history.entries[0]["trajectory"]
    assert len(trajectory["turns"]) == 1
    turn = trajectory["turns"][0]
    assert turn["turn_index"] == 0
    assert turn["request_message"]["role"] == "human"
    assert turn["request_message"]["content"] == "Process the supplied evidence."
    assert turn["response_message"]["role"] == "ai"
    assert turn["response_message"]["content"] == "Done."
    assert turn["tool_invocations"] == []
    written = json.loads(
        (workspace.audit_directory / "trajectories/process-1.json").read_text(
            encoding="utf-8"
        )
    )
    assert written == conversation


def test_invalid_output_retries_and_preserves_attempt_numbering(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["observe"],
        nodes={
            "observe": node(
                "observe",
                node_control=control(invalid="retry", max_attempts=2),
            )
        },
    )
    runner = ScriptedRunner(
        {
            "observe": [
                {"summary": "Missing evidence."},
                {"summary": "Valid.", "evidence_refs": ["/resources/case"]},
            ]
        }
    )

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "completed"
    assert [entry["status"] for entry in workspace.history.entries] == [
        "failed",
        "completed",
    ]
    assert workspace.history.entries[0]["errors"][0]["code"] == (
        "invalid_output"
    )


@pytest.mark.parametrize(
    ("action", "expected"),
    [("needs_review", "needs_review"), ("fail", "failed")],
)
def test_invalid_output_terminal_controls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    expected: str,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["observe"],
        nodes={
            "observe": node(
                "observe",
                node_control=control(invalid=action),
            )
        },
    )

    runner = ScriptedRunner({"observe": [{"summary": "No evidence."}]})
    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == expected
    assert workspace.history.entries[0]["status"] == expected


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("block", "blocked"),
        ("needs_review", "needs_review"),
        ("fail", "failed"),
    ],
)
def test_missing_input_uses_declared_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    expected: str,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(missing=action),
            )
        },
    )
    runner = ScriptedRunner(
        {
            "process": [
                {
                    "summary": "Required case field is absent.",
                    "reason_codes": ["missing_input"],
                }
            ]
        }
    )

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == expected
    entry = workspace.history.entries[0]
    assert entry["status"] == expected
    assert entry["errors"][0]["code"] == "missing_input"
    assert entry["next_nodes"] == []


def test_invocation_retry_exhaustion_is_terminal_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(error="retry", max_attempts=2),
            )
        },
    )
    runner = ScriptedRunner(
        {"process": [RuntimeError("first"), RuntimeError("second")]}
    )

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "failed"
    assert [entry["attempt"] for entry in workspace.history.entries] == [1, 2]
    assert workspace.history.entries[-1]["errors"][0]["retryable"] is False


def test_retry_preserves_memory_written_by_failed_attempt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(error="retry", max_attempts=2),
            )
        },
    )

    class MemoryRunner:
        def run_attempt(self, *, node, attempt, messages):
            if attempt == 1:
                workspace.memory_path.write_text(
                    "Failed-attempt memory.\n",
                    encoding="utf-8",
                )
                raise RuntimeError("Retry me.")
            assert workspace.memory_path.read_text(encoding="utf-8") == (
                "Failed-attempt memory.\n"
            )
            return {
                "structured_response": {
                    "summary": "Recovered using current memory."
                }
            }

    status = coordinator(workspace, MemoryRunner(), monkeypatch).run()

    assert status == "completed"
    assert workspace.memory_path.read_text(encoding="utf-8") == (
        "Failed-attempt memory.\n"
    )


@pytest.mark.parametrize(
    ("action", "expected"),
    [("needs_review", "needs_review"), ("fail", "failed")],
)
def test_invocation_error_terminal_controls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    action: str,
    expected: str,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(error=action),
            )
        },
    )

    runner = ScriptedRunner({"process": [RuntimeError("Agent failed.")]})
    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == expected
    entry = workspace.history.entries[0]
    assert entry["status"] == expected
    assert entry["errors"][0]["code"] == "invocation_error"


def test_create_coordinator_uses_shared_model_and_checkpointer(tmp_path):
    workspace, _ = create_workspace(tmp_path, nodes={"check": node("process")}, entries=["check"])
    model = FakeMessagesListChatModel(responses=[])
    checkpointer = InMemorySaver()
    coordinator = create_coordinator(workspace=workspace, model=model, checkpointer=checkpointer)

    assert coordinator.workspace is workspace
    assert coordinator.executor.model is coordinator.hook.model is model
    assert coordinator.executor.checkpointer is coordinator.hook.checkpointer is checkpointer
    assert coordinator.hook.profile_key == "aws"


def test_create_coordinator_accepts_separate_hook_configuration(tmp_path):
    workspace, _ = create_workspace(tmp_path, nodes={"check": node("process")}, entries=["check"])
    model = FakeMessagesListChatModel(responses=[])
    hook_model = FakeMessagesListChatModel(responses=[])
    tracking = TrackingSettings(usage=False, trajectory=False)
    coordinator = create_coordinator(
        workspace=workspace, model=model, checkpointer=InMemorySaver(),
        hook_model=hook_model, hook_model_id="hook-model", hook_profile_key="hook-provider",
        tracking=tracking,
    )

    assert coordinator.hook.model is hook_model
    assert coordinator.hook.model_id == "hook-model"
    assert coordinator.hook.profile_key == "hook-provider"
    assert coordinator.tracking is tracking
    assert coordinator.hook.track_usage is False
    assert coordinator.hook.track_trajectory is False
