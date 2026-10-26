import json
from pathlib import Path
from typing import Any, get_args

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langgraph.checkpoint.memory import InMemorySaver

from executor.graph import PolicyGraph
from executor.runtime import (
    ExecutionStatus,
    create_coordinator,
)
from executor.settings import TrackingSettings
from executor.workspace import ExecutionWorkspace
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


@pytest.mark.parametrize("outcome", ["left", "right"])
def test_coordinator_runs_selected_path_through_fan_in(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    outcome: str,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["choose"],
        nodes={
            "choose": node(
                "decide",
                branches={"left": ["left"], "right": ["right"]},
            ),
            "left": node("process", next_nodes=["merge"]),
            "right": node("process", next_nodes=["merge"]),
            "merge": node("process"),
        },
    )
    runner = ScriptedRunner(
        {
            "choose": [
                {
                    "summary": f"Selected {outcome}.",
                    "outcome": outcome,
                    "evidence_refs": ["input://choice"],
                }
            ],
            outcome: [{"summary": f"Ran {outcome}."}],
            "merge": [{"summary": "Merged."}],
        }
    )

    assert coordinator(workspace, runner, monkeypatch).run() == "completed"
    assert runner.calls == [("choose", 1), (outcome, 1), ("merge", 1)]
    assert [entry["node_id"] for entry in workspace.history.entries] == [
        "choose",
        outcome,
        "merge",
    ]


def test_resume_continues_at_fan_in_node(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["choose"],
        nodes={
            "choose": node(
                "decide",
                branches={"left": ["left"], "right": ["right"]},
            ),
            "left": node("process", next_nodes=["merge"]),
            "right": node("process", next_nodes=["merge"]),
            "merge": node("process"),
        },
    )
    initial = ScriptedRunner(
        {
            "choose": [
                {
                    "summary": "Selected left.",
                    "outcome": "left",
                    "evidence_refs": ["input://choice"],
                }
            ],
            "left": [{"summary": "Ran left."}],
        }
    )
    execution = coordinator(workspace, initial, monkeypatch)
    assert execution.step() is None
    assert execution.step() is None

    reloaded = ExecutionWorkspace.load(
        workspace.root,
        graph=PolicyGraph.load(package),
    )
    resumed = ScriptedRunner({"merge": [{"summary": "Merged."}]})

    assert coordinator(reloaded, resumed, monkeypatch).resume() == "completed"
    assert resumed.calls == [("merge", 1)]
    assert [entry["node_id"] for entry in reloaded.history.entries] == [
        "choose",
        "left",
        "merge",
    ]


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
    execution.node_executor.current_usage = {
        "input_tokens": 100,
        "output_tokens": 20,
        "cache_read_tokens": 40,
        "cache_write_tokens": 0,
        "model_latency_ms": 125,
        "call_latency_ms": 140,
    }

    assert execution.run() == "completed"
    assert workspace.history.entries[0]["usage"] == (
        execution.node_executor.current_usage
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


def test_coordinator_writes_trajectory_and_records_its_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    class _RunnerWithMessages:
        def run_attempt(self, *, node: Any, attempt: int, messages: Any) -> Any:
            return {
                "structured_response": {"summary": "Done."},
                "messages": [{"type": "human", "content": "hi"}],
            }

    execution = coordinator(workspace, _RunnerWithMessages(), monkeypatch)

    assert execution.run() == "completed"
    trajectory_path = "trajectories/process-1.json"
    written = json.loads(
        (workspace.audit_directory / trajectory_path).read_text(
            encoding="utf-8"
        )
    )
    assert written == [{"type": "human", "content": "hi"}]


def test_node_result_memory_update_is_persisted_without_a_tool_call(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Memory rides on the structured result, costing no extra model turn."""

    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    class _RunnerWritingMemory:
        def run_attempt(self, *, node: Any, attempt: int, messages: Any) -> Any:
            return {
                "structured_response": {
                    "summary": "Done.",
                    "memory": {
                        "working_variables_overrides": {
                            "ytd_ei": {
                                "definition": "Year-to-date EI deduction.",
                                "scope_kind": "Document",
                                "value": {"document_1": 926.05},
                            }
                        }
                    },
                }
            }

    execution = coordinator(workspace, _RunnerWritingMemory(), monkeypatch)

    assert execution.run() == "completed"
    persisted = workspace.memory_path.read_text(encoding="utf-8")
    assert "ytd_ei" in persisted
    assert "926.05" in persisted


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


def test_missing_input_retry_escalates_for_review_after_exhaustion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(missing="retry", max_attempts=3),
            )
        },
    )
    reported = {
        "summary": "Required case field is absent.",
        "reason_codes": ["missing_input"],
    }
    runner = ScriptedRunner({"process": [reported, reported, reported]})

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "needs_review"
    entries = workspace.history.entries
    assert [entry["attempt"] for entry in entries] == [1, 2, 3]
    assert [entry["status"] for entry in entries] == [
        "failed",
        "failed",
        "needs_review",
    ]
    assert [entry["errors"][0]["retryable"] for entry in entries] == [
        True,
        True,
        False,
    ]
    assert {entry["errors"][0]["code"] for entry in entries} == {"missing_input"}


@pytest.mark.parametrize(
    ("node_control", "expected"),
    [
        (control(broken="needs_review", missing="block"), "needs_review"),
        (control(broken="fail", missing="block"), "failed"),
    ],
    ids=["needs_review", "fail"],
)
def test_broken_workspace_uses_its_own_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    node_control: dict[str, Any],
    expected: str,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process", node_control=node_control)},
    )
    # An unavailable skill is the cheapest way to fail specification building.
    monkeypatch.setattr(PolicyGraph, "skill_names", lambda *_: ["required"])
    runner = ScriptedRunner({"process": []})

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == expected
    entry = workspace.history.entries[0]
    assert entry["status"] == expected
    assert entry["errors"][0]["code"] == "broken_workspace"
    assert entry["agent_record"] is None


def test_invocation_retry_exhaustion_escalates_for_review(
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

    assert status == "needs_review"
    assert [entry["attempt"] for entry in workspace.history.entries] == [1, 2]
    assert workspace.history.entries[-1]["status"] == "needs_review"
    assert workspace.history.entries[-1]["errors"][0]["retryable"] is False


def test_provider_failure_does_not_use_node_retries(tmp_path, monkeypatch):
    class RequestFailure(RuntimeError):
        error_code = "provider_failure"
        retryable = False

    workspace, _ = create_workspace(
        tmp_path, entries=["process"], nodes={
            "process": node("process", node_control=control(error="retry", max_attempts=3)),
        },
    )
    runner = ScriptedRunner({"process": [RequestFailure("Request retries exhausted.")]})

    assert coordinator(workspace, runner, monkeypatch).run() == "needs_review"
    assert runner.calls == [("process", 1)]
    assert workspace.history.entries[-1]["errors"][0]["code"] == "provider_failure"
    assert workspace.history.entries[-1]["errors"][0]["message"] == "Request retries exhausted."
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


def test_invocation_error_persists_recovered_trajectory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(error="needs_review"),
            )
        },
    )
    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [RuntimeError("Agent failed.")]}),
        monkeypatch,
    )
    recovered = [
        {"type": "human", "content": "Do the work."},
        {"type": "ai", "content": "Working."},
    ]
    monkeypatch.setattr(
        execution.node_executor,
        "latest_attempt_messages",
        lambda *_: recovered,
    )

    assert execution.run() == "needs_review"

    trajectory_path = workspace.audit_directory / "trajectories/process-1.json"
    assert json.loads(trajectory_path.read_text(encoding="utf-8")) == recovered
    turns = workspace.history.entries[0]["trajectory"]["turns"]
    assert len(turns) == 1
    assert turns[0]["request_message"]["content"] == "Do the work."
    assert turns[0]["response_message"]["content"] == "Working."


def test_create_coordinator_uses_shared_model_and_checkpointer(tmp_path):
    workspace, _ = create_workspace(
        tmp_path, nodes={"check": node("process")}, entries=["check"]
    )
    model = FakeMessagesListChatModel(responses=[])
    checkpointer = InMemorySaver()
    coord = create_coordinator(
        workspace=workspace, model=model, checkpointer=checkpointer
    )

    assert coord.workspace is workspace
    assert coord.node_executor.model is coord.hook_executor.model is model
    assert coord.node_executor.checkpointer is coord.hook_executor.checkpointer is checkpointer
    assert coord.hook_executor.profile_key == "aws"


def test_create_coordinator_accepts_separate_hook_configuration(tmp_path):
    workspace, _ = create_workspace(
        tmp_path, nodes={"check": node("process")}, entries=["check"]
    )
    model = FakeMessagesListChatModel(responses=[])
    hook_model = FakeMessagesListChatModel(responses=[])
    tracking = TrackingSettings(usage=False, trajectory=False)
    coord = create_coordinator(
        workspace=workspace,
        model=model,
        checkpointer=InMemorySaver(),
        hook_model=hook_model,
        hook_model_id="hook-model",
        hook_profile_key="hook-provider",
        tracking=tracking,
    )

    assert coord.hook_executor.model is hook_model
    assert coord.hook_executor.model_id == "hook-model"
    assert coord.hook_executor.profile_key == "hook-provider"
    assert coord.tracking is tracking
    assert coord.hook_executor.track_usage is False
    assert coord.hook_executor.track_trajectory is False


def test_resume_records_interrupted_attempt_once_then_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(error="retry", max_attempts=2),
            )
        },
    )
    interrupted = ScriptedRunner({"process": [KeyboardInterrupt()]})
    execution = coordinator(workspace, interrupted, monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        execution.run()
    assert workspace.history.entries == ()

    graph = PolicyGraph.load(package)
    reloaded = ExecutionWorkspace.load(
        workspace.root,
        graph=graph,
    )
    retry = ScriptedRunner({"process": [{"summary": "Recovered."}]})
    resumed = coordinator(
        reloaded,
        retry,
        monkeypatch,
        has_checkpoint=True,
    )
    state = resumed.resume()

    assert state == "completed"
    assert retry.calls == [("process", 2)]
    assert [entry["attempt"] for entry in reloaded.history.entries] == [1, 2]
    assert reloaded.history.entries[0]["errors"][0]["code"] == "interrupted"
    assert reloaded.history.entries[1]["status"] == "completed"

    again = ExecutionWorkspace.load(
        workspace.root,
        graph=PolicyGraph.load(package),
    )
    final_state = coordinator(
        again,
        ScriptedRunner({}),
        monkeypatch,
    ).resume()
    assert final_state == "completed"
    assert len(again.history.entries) == 2


def test_resume_reruns_same_attempt_when_no_checkpoint_exists(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    interrupted = coordinator(
        workspace,
        ScriptedRunner({"process": [KeyboardInterrupt()]}),
        monkeypatch,
    )
    with pytest.raises(KeyboardInterrupt):
        interrupted.run()

    reloaded = ExecutionWorkspace.load(
        workspace.root,
        graph=PolicyGraph.load(package),
    )
    retry = ScriptedRunner({"process": [{"summary": "Recovered."}]})
    state = coordinator(reloaded, retry, monkeypatch).resume()

    assert state == "completed"
    assert retry.calls == [("process", 1)]
    assert [entry["attempt"] for entry in reloaded.history.entries] == [1]


def test_resume_does_not_duplicate_history_finalized_before_checkpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    original_append = workspace.history.append

    def append_then_interrupt(entry: dict) -> None:
        original_append(entry)
        raise KeyboardInterrupt()

    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )
    with monkeypatch.context() as patch:
        patch.setattr(
            type(workspace.history),
            "append",
            lambda self, entry: append_then_interrupt(entry),
        )
        with pytest.raises(KeyboardInterrupt):
            execution.run()
    assert len(workspace.history.entries) == 1

    reloaded = ExecutionWorkspace.load(
        workspace.root,
        graph=PolicyGraph.load(package),
    )
    state = coordinator(
        reloaded,
        ScriptedRunner({}),
        monkeypatch,
    ).resume()
    assert state == "completed"
    assert len(reloaded.history.entries) == 1
