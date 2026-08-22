import json
from dataclasses import asdict
from pathlib import Path
from typing import get_args

import pytest

from executor.conversation import evaluate_conversation_case
from executor.node import NodeResult
from executor.runtime import (
    ExecutionStatus,
)
from executor.usage import ModelCall
from model_errors import (
    MalformedModelOutputError,
    ModelToolCallLimitError,
    ModelToolExecutionIncompleteError,
)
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


def test_malformed_model_output_uses_invalid_output_retry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(invalid="retry", max_attempts=2),
            )
        },
    )
    runner = ScriptedRunner(
        {
            "process": [
                MalformedModelOutputError("Malformed tool arguments."),
                {"summary": "Recovered."},
            ]
        }
    )

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "completed"
    assert runner.calls == [("process", 1), ("process", 2)]
    assert [entry["status"] for entry in workspace.history.entries] == [
        "failed",
        "completed",
    ]
    error = workspace.history.entries[0]["errors"][0]
    assert error["code"] == "invalid_output"
    assert error["retryable"] is True


def test_tool_call_limit_uses_distinct_retryable_error_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(invalid="retry", max_attempts=2),
            )
        },
    )
    runner = ScriptedRunner(
        {
            "process": [
                ModelToolCallLimitError("Tool call limit reached."),
                {"summary": "Recovered with a normal retry."},
            ]
        }
    )

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "completed"
    assert runner.calls == [("process", 1), ("process", 2)]
    error = workspace.history.entries[0]["errors"][0]
    assert error["code"] == "tool_call_limit"
    assert error["retryable"] is True


def test_incomplete_tool_execution_uses_invalid_output_retry_policy(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(invalid="retry", max_attempts=2),
            )
        },
    )
    runner = ScriptedRunner(
        {
            "process": [
                ModelToolExecutionIncompleteError("Action did not succeed."),
                {"summary": "Recovered with a successful action."},
            ]
        }
    )

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "completed"
    assert runner.calls == [("process", 1), ("process", 2)]
    error = workspace.history.entries[0]["errors"][0]
    assert error["code"] == "tool_execution_incomplete"
    assert error["retryable"] is True


def test_runtime_accepts_pydantic_structured_response(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    runner = ScriptedRunner(
        {"process": [NodeResult(summary="Completed.")]}
    )

    status = coordinator(workspace, runner, monkeypatch).run()

    assert status == "completed"
    assert workspace.history.entries[0]["result"]["summary"] == "Completed."


def test_output_schema_failure_uses_invalid_output_control(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    output_schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "approval": {"type": "string", "pattern": "^approved$"},
        },
        "required": ["approval"],
    }
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        output_schemas={"process": output_schema},
    )
    runner = ScriptedRunner(
        {"process": [{"summary": "Rejected.", "state_updates": {"approval": "rejected"}}]}
    )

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


def test_incremental_conversation_waits_then_advances_to_expected_end_node(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["authenticate"],
        nodes={
            "authenticate": node(
                "decide",
                branches={"authenticated": ["review_transaction"], "end": []},
                node_control=control(max_attempts=1),
            ),
            "review_transaction": node(
                "process",
                node_control=control(max_attempts=1),
            ),
        },
    )

    class ConversationRunner(ScriptedRunner):
        def __init__(self) -> None:
            super().__init__(
                {
                    "authenticate": [
                        {
                            "summary": "Caller identity is not yet available.",
                            "reason_codes": ["missing_input"],
                        },
                        {
                            "summary": "Caller authenticated.",
                            "outcome": "authenticated",
                            "evidence_refs": ["conversation:2"],
                        },
                    ],
                    "review_transaction": [
                        {
                            "summary": "Transaction details are not yet available.",
                            "reason_codes": ["missing_input"],
                        }
                    ],
                }
            )
            self.messages: list[tuple[dict[str, str], ...]] = []

        def run_attempt(self, *, node, attempt, messages):
            self.messages.append(tuple(messages))
            return super().run_attempt(
                node=node,
                attempt=attempt,
                messages=messages,
            )

    runner = ConversationRunner()
    execution = coordinator(workspace, runner, monkeypatch)
    test_case = {
        "conversation": [
            [{"speaker": "client", "text": "I need to dispute a charge."}],
            [
                {
                    "speaker": "dispute_agent",
                    "text": "Please authenticate your identity.",
                },
                {"speaker": "client", "text": "Authentication completed."},
            ],
        ],
        "end_node": "review_transaction",
    }

    assert execution.start_conversation().node_id == "authenticate"
    first = execution.advance_conversation(test_case["conversation"][0])
    assert first.status == "waiting"
    assert first.node_id == "authenticate"
    assert workspace.history.entries == ()

    second = execution.advance_conversation(test_case["conversation"][1])
    assert second.status == "waiting"
    assert second.node_id == "review_transaction"
    final = execution.finish_conversation()

    assert final.node_id == test_case["end_node"]
    assert [entry["node_id"] for entry in workspace.history.entries] == [
        "authenticate"
    ]
    assert runner.calls == [
        ("authenticate", 1),
        ("authenticate", 1),
        ("review_transaction", 1),
    ]
    assert runner.messages[0] == (
        {"role": "user", "content": "I need to dispute a charge."},
    )
    assert runner.messages[1] == (
        {"role": "assistant", "content": "Please authenticate your identity."},
        {"role": "user", "content": "Authentication completed."},
    )
    assert runner.messages[2] == runner.messages[0] + runner.messages[1]


def test_incremental_missing_input_does_not_consume_attempt_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(max_attempts=1),
            )
        },
    )
    missing = {
        "summary": "More conversation is required.",
        "reason_codes": ["missing_input"],
    }
    runner = ScriptedRunner(
        {"process": [missing, missing, missing, {"summary": "Done."}]}
    )
    execution = coordinator(workspace, runner, monkeypatch)
    execution.start_conversation()

    for index in range(3):
        result = execution.advance_conversation(f"Conversation part {index + 1}")
        assert result.status == "waiting"
        assert result.node_id == "process"
        assert result.message == "More conversation is required."
        assert workspace.history.entries == ()

    result = execution.advance_conversation("Final conversation part")

    assert result.status == "completed"
    assert result.node_id == "process"
    assert runner.calls == [("process", 1)] * 4
    assert len(workspace.history.entries) == 1
    assert workspace.history.entries[0]["attempt"] == 1


def test_conversation_case_evaluator_compares_final_node_exactly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["review_transaction"],
        nodes={"review_transaction": node("process")},
    )
    missing = {
        "summary": "More transaction details are required.",
        "reason_codes": ["missing_input"],
    }
    runner = ScriptedRunner(
        {"review_transaction": [missing, missing]}
    )

    result = evaluate_conversation_case(
        coordinator(workspace, runner, monkeypatch),
        {
            "conversation": [
                {"role": "client", "content": "I do not recognize a charge."},
                {"role": "agent", "content": "Which transaction is it?"},
            ],
            "end_node": "review_transaction",
        },
    )

    assert result.passed is True
    assert result.expected_end_node == "review_transaction"
    assert result.actual_end_node == "review_transaction"
    assert result.status == "waiting"
    assert result.chunks_consumed == 2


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
