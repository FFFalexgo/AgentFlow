"""Deterministic execution loop for policy graph node attempts."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel

from executor.agent.deepagent import NodeExecutor
from executor.hooks import HookExecutor
from executor.node import NodeExecutionSpec, NodeExecutionSpecError, NodeResult
from executor.validation import validate_node_output_schema, validate_node_result
from executor.workspace import ExecutionWorkspace
from model_errors import (
    MalformedModelOutputError,
    ModelToolCallLimitError,
    ModelToolExecutionIncompleteError,
)

ExecutionStatus = Literal[
    "completed",
    "failed",
    "blocked",
    "needs_review",
]
ConversationExecutionStatus = ExecutionStatus | Literal["waiting"]


@dataclass(frozen=True, slots=True)
class ConversationExecutionResult:
    """Position reached after one incremental conversation update."""

    status: ConversationExecutionStatus
    node_id: str | None
    message: str | None = None


class ExecutionRuntimeError(RuntimeError):
    """Raised when execution state cannot be reconstructed safely."""


class ExecutionCoordinator:
    """Execute one workspace directly from its graph and finalized history."""

    def __init__(
        self,
        *,
        workspace: ExecutionWorkspace,
        executor: NodeExecutor,
        hook: HookExecutor,
    ) -> None:
        if executor.workspace is not workspace:
            raise ExecutionRuntimeError(
                "The node executor must use the coordinator workspace."
            )
        if hook.workspace is not workspace:
            raise ExecutionRuntimeError(
                "The hook executor must use the coordinator workspace."
            )
        self.workspace = workspace
        self.executor = executor
        self.hook = hook
        self.entry_index = 0
        self.current_node_id: str | None = None
        self.attempts: dict[str, int] = {}
        self.status: ExecutionStatus | None = None
        self._agent_running = False
        self._last_node_id: str | None = None
        self._conversation_started = False
        self._conversation_finished = False
        self._conversation_messages: list[dict[str, Any]] = []
        self._conversation_attempts_seen: set[tuple[str, int]] = set()
        self._waiting_message: str | None = None

    @property
    def current_usage(self) -> Mapping[str, int] | None:
        """Return live usage only while a node agent is running."""

        return self.executor.current_usage if self._agent_running else None

    def run(self) -> ExecutionStatus:
        """Execute a new workspace with empty finalized history."""

        if self.workspace.history.entries:
            raise ExecutionRuntimeError(
                "A new execution requires empty history; use resume()."
            )
        self.hook.pre_run()
        self.entry_index = 0
        self.current_node_id = self.workspace.graph.entry_nodes[0]
        self.attempts = {}
        self.status = None
        status = self._continue_execution()
        self.hook.post_run()
        return status

    def start_conversation(self) -> ConversationExecutionResult:
        """Initialize an execution that will receive conversation incrementally."""

        if self._conversation_started:
            raise ExecutionRuntimeError("Conversation execution already started.")
        if self.workspace.history.entries:
            raise ExecutionRuntimeError(
                "A new conversation execution requires empty history."
            )
        self.hook.pre_run()
        self.entry_index = 0
        self.current_node_id = self.workspace.graph.entry_nodes[0]
        self.attempts = {}
        self.status = None
        self._last_node_id = None
        self._conversation_started = True
        self._conversation_finished = False
        self._conversation_messages = []
        self._conversation_attempts_seen = set()
        self._waiting_message = None
        return self._conversation_result()

    def advance_conversation(
        self,
        messages: str | Mapping[str, Any] | Sequence[Mapping[str, Any]],
    ) -> ConversationExecutionResult:
        """Apply one new conversation chunk and advance until evidence runs out."""

        if not self._conversation_started:
            raise ExecutionRuntimeError(
                "Call start_conversation() before supplying messages."
            )
        if self._conversation_finished:
            raise ExecutionRuntimeError("Conversation execution already finished.")
        if self.status is not None:
            self._finish_conversation()
            return self._conversation_result()

        new_messages = _normalize_conversation_messages(messages)
        self._conversation_messages.extend(new_messages)

        while self.status is None:
            if self.current_node_id is None:
                self.status = "completed"
                break
            node_id = self._current_node()
            attempt = self.attempts.get(node_id, 0) + 1
            attempt_key = (node_id, attempt)
            if attempt_key in self._conversation_attempts_seen:
                attempt_messages = new_messages
            else:
                attempt_messages = tuple(self._conversation_messages)
                self._conversation_attempts_seen.add(attempt_key)
            waiting = self._run_current_node(
                messages=attempt_messages,
                wait_on_missing=True,
            )
            if waiting:
                return self._conversation_result()

        self._finish_conversation()
        return self._conversation_result()

    def finish_conversation(self) -> ConversationExecutionResult:
        """Close an incremental run and report its final graph position."""

        if not self._conversation_started:
            raise ExecutionRuntimeError("Conversation execution has not started.")
        self._finish_conversation()
        return self._conversation_result()

    def resume(self) -> ExecutionStatus:
        """Resume by reconstructing position from finalized history."""

        self.hook.pre_run()
        self._rebuild_from_history()
        if self.status is not None:
            self.hook.post_run()
            return self.status

        node_id = self._current_node()
        attempt = self.attempts.get(node_id, 0) + 1
        if self.executor.has_attempt_checkpoint(node_id, attempt):
            self.attempts[node_id] = attempt
            now = datetime.now(timezone.utc)
            self._record_failure(
                node_id=node_id,
                attempt=attempt,
                started_at=now,
                completed_at=now,
                error_code="interrupted",
                error_message=(
                    "The Deep Agent attempt checkpoint exists without a "
                    "finalized history entry."
                ),
                control_name="on_error",
                agent_invoked=True,
            )
        if self.status is not None:
            self.hook.post_run()
            return self.status
        status = self._continue_execution()
        self.hook.post_run()
        return status

    def _continue_execution(self) -> ExecutionStatus:
        while self.status is None:
            if self.current_node_id is None:
                self.status = "completed"
                break
            self._run_current_node()
        return self.status

    def _run_current_node(
        self,
        *,
        messages: Sequence[Mapping[str, Any]] | None = None,
        wait_on_missing: bool = False,
    ) -> bool:
        node_id = self._current_node()
        self._last_node_id = node_id
        node = self.workspace.graph.node(node_id)
        attempt = self.attempts.get(node_id, 0) + 1
        started_at = datetime.now(timezone.utc)

        try:
            spec = NodeExecutionSpec(
                workspace=self.workspace,
                node_id=node_id,
            )
        except NodeExecutionSpecError as error:
            self.attempts[node_id] = attempt
            self._record_failure(
                node_id=node_id,
                attempt=attempt,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error_code="missing_input",
                error_message=str(error),
                control_name="on_missing_input",
                agent_invoked=False,
            )
            return False

        self._agent_running = True
        try:
            raw = self.executor.run_attempt(
                node=spec,
                attempt=attempt,
                messages=messages or (
                    {
                        "role": "user",
                        "content": (
                            "Execute the current node using the available "
                            "workspace evidence."
                        ),
                    },
                ),
            )
        except ModelToolCallLimitError as error:
            self.attempts[node_id] = attempt
            self._record_failure(
                node_id=node_id,
                attempt=attempt,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error_code="tool_call_limit",
                error_message=str(error),
                control_name="on_invalid_output",
                agent_invoked=True,
            )
            return False
        except ModelToolExecutionIncompleteError as error:
            self.attempts[node_id] = attempt
            self._record_failure(
                node_id=node_id,
                attempt=attempt,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error_code="tool_execution_incomplete",
                error_message=str(error),
                control_name="on_invalid_output",
                agent_invoked=True,
            )
            return False
        except MalformedModelOutputError as error:
            self.attempts[node_id] = attempt
            self._record_failure(
                node_id=node_id,
                attempt=attempt,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error_code="invalid_output",
                error_message=str(error),
                control_name="on_invalid_output",
                agent_invoked=True,
            )
            return False
        except Exception as error:
            self.attempts[node_id] = attempt
            self._record_failure(
                node_id=node_id,
                attempt=attempt,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error_code="invocation_error",
                error_message=str(error),
                control_name="on_error",
                agent_invoked=True,
            )
            return False
        finally:
            self._agent_running = False

        try:
            if not isinstance(raw, Mapping):
                raise ValueError(
                    "Deep Agent response must be a mapping containing "
                    "structured_response."
                )
            structured_response = raw["structured_response"]
            if isinstance(structured_response, BaseModel):
                structured_response = structured_response.model_dump()
            result = NodeResult.model_validate(structured_response)
            if "missing_input" in result.reason_codes:
                if wait_on_missing:
                    self._waiting_message = result.summary
                    if self.executor.record_model_calls:
                        self.workspace.append_model_calls(
                            node_id,
                            attempt,
                            self.executor.current_model_calls,
                        )
                    return True
                self.attempts[node_id] = attempt
                self._record_failure(
                    node_id=node_id,
                    attempt=attempt,
                    started_at=started_at,
                    completed_at=datetime.now(timezone.utc),
                    error_code="missing_input",
                    error_message=result.summary,
                    control_name="on_missing_input",
                    agent_invoked=True,
                )
                return False
            validate_node_result(result, node)
            validate_node_output_schema(result, spec.output_schema)
        except (KeyError, TypeError, ValueError) as error:
            self.attempts[node_id] = attempt
            self._record_failure(
                node_id=node_id,
                attempt=attempt,
                started_at=started_at,
                completed_at=datetime.now(timezone.utc),
                error_code="invalid_output",
                error_message=str(error),
                control_name="on_invalid_output",
                agent_invoked=True,
            )
            return False

        self.attempts[node_id] = attempt
        self._waiting_message = None
        state_updates = dict(result.state_updates)
        state_updates[f"node_result.{node_id}"] = result.model_dump(
            exclude={"state_updates"},
            exclude_none=True,
        )
        self.workspace.update_runtime_state(state_updates)
        next_nodes = _deterministic_route(node, result)
        completed_at = datetime.now(timezone.utc)
        entry = {
            "node_id": node_id,
            "attempt": attempt,
            "category": node["category"],
            "status": "completed",
            "started_at": started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
            "result": result.model_dump(exclude_none=True),
            "next_nodes": next_nodes,
            "agent_record": self._agent_record(),
            "usage": self.executor.current_usage,
            "errors": [],
        }
        self.workspace.history.append(entry)
        if self.executor.record_model_calls:
            self.workspace.append_model_calls(
                node_id,
                attempt,
                self.executor.current_model_calls,
            )
        self._advance(next_nodes)
        return False

    def _conversation_result(self) -> ConversationExecutionResult:
        status: ConversationExecutionStatus = self.status or "waiting"
        node_id = (
            self.current_node_id
            if self.current_node_id is not None
            else self._last_node_id
        )
        return ConversationExecutionResult(
            status=status,
            node_id=node_id,
            message=self._waiting_message if status == "waiting" else None,
        )

    def _finish_conversation(self) -> None:
        if self._conversation_finished:
            return
        self.hook.post_run()
        self._conversation_finished = True

    def _record_failure(
        self,
        *,
        node_id: str,
        attempt: int,
        started_at: datetime,
        completed_at: datetime,
        error_code: str,
        error_message: str,
        control_name: str,
        agent_invoked: bool,
    ) -> None:
        node = self.workspace.graph.node(node_id)
        action = node["control"][control_name]
        attempts_remain = attempt < node["control"]["max_attempts"]
        retry = action == "retry" and attempts_remain
        if retry:
            history_status = "failed"
        elif action == "block":
            history_status = "blocked"
            self.status = "blocked"
        elif action == "needs_review":
            history_status = "needs_review"
            self.status = "needs_review"
        else:
            history_status = "failed"
            self.status = "failed"

        entry = {
            "node_id": node_id,
            "attempt": attempt,
            "category": node["category"],
            "status": history_status,
            "started_at": started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
            "result": None,
            "next_nodes": [],
            "agent_record": self._agent_record() if agent_invoked else None,
            "usage": self.executor.current_usage if agent_invoked else None,
            "errors": [
                {
                    "code": error_code,
                    "message": error_message or error_code,
                    "at": completed_at.isoformat(),
                    "retryable": retry,
                }
            ],
        }
        self.workspace.history.append(entry)
        if agent_invoked and self.executor.record_model_calls:
            self.workspace.append_model_calls(
                node_id,
                attempt,
                self.executor.current_model_calls,
            )

    def _rebuild_from_history(self) -> None:
        entries = self.workspace.history.entries
        graph_entries = self.workspace.graph.entry_nodes
        self.entry_index = 0
        self.current_node_id = graph_entries[0]
        self.attempts = {}
        self.status = None

        for index, entry in enumerate(entries):
            node_id = self._current_node()
            if entry["node_id"] != node_id:
                raise ExecutionRuntimeError(
                    f"History entry {index} records node "
                    f"{entry['node_id']!r}; expected {node_id!r}."
                )
            self.attempts[node_id] = entry["attempt"]
            if entry["status"] == "completed":
                self._advance(list(entry["next_nodes"]))
                continue
            if entry["status"] in {"blocked", "needs_review"}:
                self.status = entry["status"]
            else:
                node = self.workspace.graph.node(node_id)
                error_code = entry["errors"][0]["code"]
                control_name = _control_for_error(error_code)
                action = node["control"][control_name]
                if (
                    action == "retry"
                    and entry["attempt"] < node["control"]["max_attempts"]
                ):
                    continue
                self.status = (
                    "needs_review"
                    if action == "needs_review"
                    else "failed"
                )
            if index != len(entries) - 1:
                raise ExecutionRuntimeError(
                    "Finalized history continues after a terminal attempt."
                )

        if self.status is None and self.current_node_id is None:
            self.status = "completed"

    def _advance(self, next_nodes: list[str]) -> None:
        if next_nodes:
            self.current_node_id = next_nodes[0]
            return
        self.entry_index += 1
        entries = self.workspace.graph.entry_nodes
        self.current_node_id = (
            entries[self.entry_index]
            if self.entry_index < len(entries)
            else None
        )

    def _current_node(self) -> str:
        if self.current_node_id is None:
            raise ExecutionRuntimeError("Execution has no current node.")
        return self.current_node_id

    def _agent_record(self) -> dict[str, str]:
        return {
            "provider": self.executor.provider,
            "model": self.executor.model_id,
            "reasoning_effort": self.executor.reasoning_effort,
        }


def _deterministic_route(
    node: Mapping[str, Any],
    result: NodeResult,
) -> list[str]:
    if node["category"] == "decide":
        if result.outcome is None:
            raise ExecutionRuntimeError("Validated Decide result has no outcome.")
        return list(node["branches"][result.outcome]["next"])
    return list(node["next"])


def _control_for_error(error_code: str) -> str:
    if error_code == "missing_input":
        return "on_missing_input"
    if error_code in {
        "invalid_output",
        "tool_call_limit",
        "tool_execution_incomplete",
    }:
        return "on_invalid_output"
    return "on_error"


def _normalize_conversation_messages(
    messages: str | Mapping[str, Any] | Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    """Normalize one client/agent conversation chunk for the node executor."""

    if isinstance(messages, str):
        values: Sequence[Mapping[str, Any]] = (
            {"role": "user", "content": messages},
        )
    elif isinstance(messages, Mapping):
        values = (messages,)
    else:
        values = messages
    if not values:
        raise ValueError("A conversation chunk must contain at least one message.")

    role_aliases = {
        "agent": "assistant",
        "assistant": "assistant",
        "dispute_agent": "assistant",
        "client": "user",
        "customer": "user",
        "user": "user",
    }
    normalized: list[dict[str, Any]] = []
    for message in values:
        if not isinstance(message, Mapping):
            raise TypeError("Each conversation message must be a mapping.")
        raw_role = message.get("role", message.get("speaker"))
        if not isinstance(raw_role, str):
            raise ValueError("Each conversation message requires a role or speaker.")
        role = role_aliases.get(raw_role.strip().lower())
        if role is None:
            raise ValueError(f"Unsupported conversation role: {raw_role!r}.")
        content = message.get("content", message.get("text"))
        if not isinstance(content, str) or not content.strip():
            raise ValueError("Each conversation message requires non-empty text.")
        normalized.append({"role": role, "content": content.strip()})
    return tuple(normalized)
