"""Incremental conversation test-case evaluation."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from executor.runtime import (
    ConversationExecutionStatus,
    ExecutionCoordinator,
)


@dataclass(frozen=True, slots=True)
class ConversationCaseResult:
    """Exact end-node comparison for one conversation test case."""

    expected_end_node: str
    actual_end_node: str | None
    status: ConversationExecutionStatus
    passed: bool
    chunks_consumed: int


def evaluate_conversation_case(
    coordinator: ExecutionCoordinator,
    test_case: Mapping[str, Any],
) -> ConversationCaseResult:
    """Feed a test conversation incrementally and score its final node."""

    expected_end_node = test_case.get("end_node")
    if not isinstance(expected_end_node, str) or not expected_end_node:
        raise ValueError("Conversation test case requires a non-empty end_node.")
    try:
        coordinator.workspace.graph.node(expected_end_node)
    except KeyError as error:
        raise ValueError(
            f"Conversation test case references unknown end_node: "
            f"{expected_end_node!r}."
        ) from error

    chunks = _conversation_chunks(test_case.get("conversation"))
    result = coordinator.start_conversation()
    consumed = 0
    for chunk in chunks:
        if result.status != "waiting":
            break
        result = coordinator.advance_conversation(chunk)
        consumed += 1
    result = coordinator.finish_conversation()
    return ConversationCaseResult(
        expected_end_node=expected_end_node,
        actual_end_node=result.node_id,
        status=result.status,
        passed=result.node_id == expected_end_node,
        chunks_consumed=consumed,
    )


def _conversation_chunks(value: Any) -> Sequence[Any]:
    if isinstance(value, (str, Mapping)):
        return (value,)
    if not isinstance(value, Sequence) or not value:
        raise ValueError(
            "Conversation test case requires a non-empty conversation."
        )
    return value
