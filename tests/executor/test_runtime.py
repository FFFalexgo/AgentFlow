import json
from dataclasses import asdict
from pathlib import Path
from typing import get_args

import pytest

from executor.runtime import (
    ExecutionStatus,
)
from executor.usage import ModelCall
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
    assert not workspace.model_calls_path.exists()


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
        "model_call_count": 1,
        "tool_call_counts": {},
        "input_tokens": 100,
        "output_tokens": 20,
        "cache_read_tokens": 40,
        "cache_write_tokens": 0,
        "model_latency_ms": 125,
    }
    execution.executor.current_model_calls = [
        ModelCall(
            call_index=1,
            input_tokens=100,
            output_tokens=20,
            cache_read_tokens=40,
            cache_write_tokens=0,
            model_latency_ms=125,
        )
    ]
    execution.executor.record_model_calls = True

    assert execution.run() == "completed"
    assert workspace.history.entries[0]["usage"] == (
        execution.executor.current_usage
    )
    assert "model_calls" not in workspace.history.entries[0]
    assert workspace.history.entries[0]["agent_record"] == {
        "provider": "test-provider",
        "model": "test-model-id",
        "reasoning_effort": "none",
    }
    records = [
        json.loads(line)
        for line in workspace.model_calls_path.read_text(
            encoding="utf-8"
        ).splitlines()
    ]
    assert records == [
        {
            "node_id": "process",
            "attempt": 1,
            **asdict(execution.executor.current_model_calls[0]),
        }
    ]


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


def test_output_schema_failure_uses_invalid_output_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output_schema = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "summary",
            "evidence_refs",
            "reason_codes",
            "state_updates",
        ],
        "properties": {
            "summary": {"type": "string", "pattern": "^approved$"},
            "evidence_refs": {"type": "array"},
            "reason_codes": {"type": "array"},
            "state_updates": {"type": "object"},
        },
    }
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        output_schemas={"process": output_schema},
    )
    runner = ScriptedRunner({"process": [{"summary": "rejected"}]})

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "failed"
    assert workspace.history.entries[0]["errors"][0]["code"] == "invalid_output"
    assert "does not match" in workspace.history.entries[0]["errors"][0]["message"]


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


def test_missing_input_retries_once_then_completes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(missing="retry", max_attempts=2),
            )
        },
    )
    runner = ScriptedRunner(
        {
            "process": [
                {
                    "summary": "Required case field is absent.",
                    "reason_codes": ["missing_input"],
                },
                {"summary": "Recovered."},
            ]
        }
    )

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "completed"
    assert [entry["attempt"] for entry in workspace.history.entries] == [1, 2]
    assert workspace.history.entries[0]["errors"][0]["retryable"] is True
    assert workspace.history.entries[1]["status"] == "completed"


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


def test_retry_applies_runtime_state_only_from_completed_attempt(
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

    class StateRunner:
        def run_attempt(self, *, node, attempt, messages):
            if attempt == 1:
                raise RuntimeError("Retry me.")
            return {
                "structured_response": {
                    "summary": "Recovered.",
                    "state_updates": {"recovered": True},
                }
            }

    status = coordinator(workspace, StateRunner(), monkeypatch).run()

    assert status == "completed"
    assert workspace.runtime_state()["recovered"] is True
    assert workspace.runtime_state()["node_result.process"] == {
        "summary": "Recovered.",
        "evidence_refs": [],
        "reason_codes": [],
    }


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
