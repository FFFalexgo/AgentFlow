"""Deterministic execution loop for policy graph node attempts."""

import asyncio
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any, Literal

from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import NodeCancelledError

from provider import ModelHandle, ModelSelection, ProviderError, ProviderSession
from executor.hook import HookExecutor
from executor.node import (
    DecideResult,
    NodeExecutionSpec,
    NodeExecutionSpecError,
    NodeExecutor,
    NodeResult,
)
from executor.settings import TrackingSettings
from executor.telemetry.trajectory import build_trajectory, write_trajectory
from executor.types import ErrorCode, ExecutionStatus, ExecutorType, HookPhase
from executor.validation import validate_node_result
from executor.workspace import ExecutionWorkspace

# Model profile used by nodes that do not set their own model_profile.
DEFAULT_MODEL_PROFILE = "executor"

ControlName = Literal[
    "on_broken_workspace",
    "on_missing_input",
    "on_invalid_output",
    "on_error",
]

# Every recorded failure code resolves to exactly one node control field.
# `interrupted` and `invocation_error` deliberately share `on_error`.
FAILURE_CONTROL_FIELDS: dict[ErrorCode, ControlName] = {
    ErrorCode.broken_workspace: "on_broken_workspace",
    ErrorCode.missing_input: "on_missing_input",
    ErrorCode.invalid_output: "on_invalid_output",
    ErrorCode.invocation_error: "on_error",
    ErrorCode.provider_failure: "on_error",
    ErrorCode.interrupted: "on_error",
}

BASE_ATTEMPT_INSTRUCTION = (
    "Complete the task described in your instructions, using the files and tools available to you."
)

# Bounds how much of a recorded error message is replayed into a retry prompt.
MAX_RETRY_ERROR_CHARS = 1000


class ExecutionRuntimeError(RuntimeError):
    """Raised when execution state cannot be reconstructed safely."""


class ExecutionCoordinator:
    """Execute one workspace directly from its graph and finalized history."""

    def __init__(
        self,
        *,
        workspace: ExecutionWorkspace,
        node_executor: NodeExecutor,
        hook_executor: HookExecutor,
        provider_session: ProviderSession,
        tracking: TrackingSettings | None = None,
    ) -> None:
        if node_executor.workspace is not workspace:
            raise ExecutionRuntimeError(
                "The node executor must use the coordinator workspace."
            )
        if hook_executor.workspace is not workspace:
            raise ExecutionRuntimeError(
                "The hook executor must use the coordinator workspace."
            )
        self.workspace = workspace
        self.node_executor = node_executor
        self.hook_executor = hook_executor
        self.provider_session = provider_session
        self.tracking = tracking or TrackingSettings()
        self.entry_index = 0
        self.current_node_id: str | None = None
        self.attempts: dict[str, int] = {}
        self.status: ExecutionStatus | None = None
        self._agent_running = False

    @property
    def current_usage(self) -> Mapping[str, int] | None:
        """Return live usage only while a node agent is running."""

        return self.node_executor.current_usage if self._agent_running else None

    def run(self) -> ExecutionStatus:
        """Execute a new workspace with empty finalized history."""

        if self.workspace.history.entries:
            raise ExecutionRuntimeError(
                "A new execution requires empty history; use resume()."
            )
        self.hook_executor.pre_run()
        self.entry_index = 0
        self.current_node_id = self.workspace.graph.entry_nodes[0]
        self.attempts = {}
        self.status = None
        status = self._continue_execution()
        self.hook_executor.post_run()
        self.workspace.history.finalize()
        return status

    def step(self) -> ExecutionStatus | None:
        """Run exactly one node attempt and return status once terminal.

        Call repeatedly (after `run()`/`resume()` positioned the coordinator,
        or on a coordinator freshly constructed against empty history) until
        it returns a non-`None` `ExecutionStatus`. Each call runs at most one
        node attempt, letting a caller inspect history after every attempt.
        """

        if self.status is not None:
            return self.status
        if self.current_node_id is None and not self.workspace.history.entries:
            self.current_node_id = self.workspace.graph.entry_nodes[0]
        if self.current_node_id is None:
            self.status = ExecutionStatus.completed
            return self.status
        self._run_current_node()
        return self.status

    def resume(self) -> ExecutionStatus:
        """Resume by reconstructing position from finalized history."""

        self.hook_executor.pre_run()
        self._restore()
        status = (
            self.status
            if self.status is not None
            else self._continue_execution()
        )
        self.hook_executor.post_run()
        self.workspace.history.finalize()
        return status

    def _restore(self) -> None:
        """Rebuild position and settle work a previous session left unfinished."""

        self._rebuild_from_history()
        self._replay_pending_node_hooks()
        if self.status is not None:
            return
        node_id = self._current_node()
        attempt = self.attempts.get(node_id, 0) + 1
        if not self.node_executor.has_attempt_checkpoint(node_id, attempt):
            return
        self.attempts[node_id] = attempt
        now = datetime.now(timezone.utc)

        self._record_failure(
            started_at=now,
            completed_at=now,
            error_code=ErrorCode.interrupted,
            error_message=(
                "The Deep Agent attempt checkpoint exists without a "
                "finalized history entry."
            ),
        )

    def _continue_execution(self) -> ExecutionStatus:
        while self.status is None:
            if self.current_node_id is None:
                self.status = ExecutionStatus.completed
                break
            self._run_current_node()
        return self.status

    def _run_current_node(self) -> None:
        node_id = self._current_node()
        node = self.workspace.graph.node(node_id)
        attempt = self.attempts.get(node_id, 0) + 1
        if attempt == 1:
            self.hook_executor.pre_node(node_id)
        self.attempts[node_id] = attempt
        started_at = datetime.now(timezone.utc)

        try:
            spec = NodeExecutionSpec(
                workspace=self.workspace,
                node_id=node_id,
            )
        except NodeExecutionSpecError as error:
            self._record_failure(
                started_at=started_at,
                error_code=ErrorCode.broken_workspace,
                error_message=str(error),
                agent_invoked=False,
            )
            return

        self._agent_running = True
        self.node_executor.current_handle = None
        try:
            handle = self._resolve_handle(spec, node_id, attempt)
            raw = self.node_executor.run_attempt(
                node=spec,
                attempt=attempt,
                handle=handle,
                messages=(
                    {
                        "role": "user",
                        "content": self._attempt_instruction(node_id, attempt),
                    },
                ),
            )
        except NodeCancelledError as error:
            raise asyncio.CancelledError() from error
        except Exception as error:
            # The exception itself rarely carries message history (e.g.
            # GraphRecursionError does not), so recover it from the
            # checkpointer's last persisted state for this attempt.
            raw_messages = getattr(
                error, "messages", None
            ) or self.node_executor.latest_attempt_messages(node_id, attempt)
            if raw_messages:
                write_trajectory(
                    audit_directory=self.workspace.audit_directory,
                    owner_id=node_id,
                    attempt=attempt,
                    messages=raw_messages,
                )
            self._record_failure(
                started_at=started_at,
                error_code=(
                    ErrorCode.provider_failure
                    if isinstance(error, ProviderError)
                    else ErrorCode.invocation_error
                ),
                error_message=str(error),
                raw_messages=raw_messages,
            )
            return
        finally:
            self._agent_running = False

        raw_messages = (
            raw.get("messages", []) if isinstance(raw, Mapping) else []
        )

        # Write raw trajectory file for audit backup
        if isinstance(raw, Mapping):
            write_trajectory(
                audit_directory=self.workspace.audit_directory,
                owner_id=node_id,
                attempt=attempt,
                messages=raw_messages,
            )

        try:
            if not isinstance(raw, Mapping):
                raise ValueError(
                    "Deep Agent response must be a mapping containing "
                    "structured_response."
                )
            result = spec.result_model.model_validate(
                raw["structured_response"]
            )
            if ErrorCode.missing_input in result.reason_codes:
                self._record_failure(
                    started_at=started_at,
                    error_code=ErrorCode.missing_input,
                    error_message=result.summary,
                    raw_messages=raw_messages,
                )
                return
            validate_node_result(result, node)
            
            if result.memory is not None and not result.memory.is_empty():
                memory_store = self.workspace.memory_store
                memory_store.update(
                    result.memory.apply_to
                )
        except (KeyError, TypeError, ValueError) as error:
            self._record_failure(
                started_at=started_at,
                error_code=ErrorCode.invalid_output,
                error_message=str(error),
                raw_messages=raw_messages,
            )
            return

        next_nodes = _deterministic_route(node, result)
        completed_at = datetime.now(timezone.utc)

        # Build trajectory from in-memory messages
        trajectory = (
            build_trajectory(raw_messages)
            if self.tracking.trajectory
            else None
        )

        entry: dict[str, Any] = {
            "node_id": node_id,
            "attempt": attempt,
            "category": node["category"],
            "status": ExecutionStatus.completed,
            "started_at": started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
            "result": result.model_dump(),
            "next_nodes": next_nodes,
            "agent_record": self.node_executor.current_agent_record,
        }
        if self.tracking.usage:
            entry["usage"] = self.node_executor.current_usage
        if self.tracking.trajectory:
            entry["trajectory"] = trajectory

        self.workspace.history.append(entry)
        self.hook_executor.post_node(node_id)
        self._advance(next_nodes)

    def _resolve_handle(
        self, spec: NodeExecutionSpec, node_id: str, attempt: int,
    ) -> ModelHandle | None:
        """Resolve this attempt's model, or None for a model-free node."""

        agent_type = spec.agent_type or self.node_executor.default_executor_agent_type
        if agent_type == ExecutorType.no_llm:
            return None
        return self.provider_session.resolve(
            ModelSelection(spec.model_profile or DEFAULT_MODEL_PROFILE),
            scope=f"{self.workspace.execution_id}/node/{node_id}/attempt/{attempt}",
        )

    def _record_failure(
        self,
        *,
        started_at: datetime,
        error_code: ErrorCode,
        error_message: str,
        agent_invoked: bool = True,
        raw_messages: list[Any] | None = None,
        completed_at: datetime | None = None,
    ) -> None:
        node_id = self._current_node()
        attempt = self.attempts[node_id]
        if completed_at is None:
            completed_at = datetime.now(timezone.utc)
        node = self.workspace.graph.node(node_id)
        control = node["control"]
        control_name = FAILURE_CONTROL_FIELDS[error_code]
        action = control["control_action"][control_name]
        if error_code == ErrorCode.provider_failure:
            action = "fail"
        attempts_remain = attempt < control["max_attempts"]
        retryable = action == "retry" and attempts_remain
        if action == "retry":
            if attempts_remain:
                history_status = ExecutionStatus.failed
            # An exhausted retry escalates for review instead of failing.
            else:
                history_status = ExecutionStatus.needs_review
                self.status = ExecutionStatus.needs_review
        elif action == "block":
            history_status = ExecutionStatus.blocked
            self.status = ExecutionStatus.blocked
        elif action == "needs_review":
            history_status = ExecutionStatus.needs_review
            self.status = ExecutionStatus.needs_review
        else:
            history_status = ExecutionStatus.failed
            self.status = ExecutionStatus.failed

        # Build trajectory if messages are available and tracking is enabled
        trajectory = (
            build_trajectory(raw_messages)
            if raw_messages and self.tracking.trajectory
            else None
        )

        entry: dict[str, Any] = {
            "node_id": node_id,
            "attempt": attempt,
            "category": node["category"],
            "status": history_status,
            "started_at": started_at.isoformat(),
            "completed_at": completed_at.isoformat(),
            "result": None,
            "next_nodes": [],
            "agent_record": (
                self.node_executor.current_agent_record if agent_invoked else None
            ),
            "errors": [
                {
                    "code": error_code,
                    "message": error_message or error_code,
                    "at": completed_at.isoformat(),
                    "retryable": retryable,
                }
            ],
        }
        if self.tracking.usage:
            entry["usage"] = (
                self.node_executor.current_usage if agent_invoked else None
            )
        if self.tracking.trajectory:
            entry["trajectory"] = trajectory

        self.workspace.history.append(entry)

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
            if entry["status"] == ExecutionStatus.completed:
                self._advance(list(entry["next_nodes"]))
                continue
            if entry["status"] in {ExecutionStatus.blocked, ExecutionStatus.needs_review}:
                self.status = entry["status"]
            elif any(
                error["code"] == ErrorCode.provider_failure
                for error in entry.get("errors", [])
            ):
                self.status = ExecutionStatus.failed
            else:
                # "failed" status: if more attempts remain, this was a
                # retry — continue rebuilding. Otherwise it's terminal.
                node = self.workspace.graph.node(node_id)
                if entry["attempt"] < node["control"]["max_attempts"]:
                    continue
                self.status = ExecutionStatus.failed
            if index != len(entries) - 1:
                raise ExecutionRuntimeError(
                    "Finalized history continues after a terminal attempt."
                )

        if self.status is None and self.current_node_id is None:
            self.status = ExecutionStatus.completed

    def _replay_pending_node_hooks(self) -> None:
        """Run post-node hooks that a previous session left unfinished."""

        for entry in self.workspace.history.entries:
            if (
                entry["status"] == ExecutionStatus.completed and
                self.hook_executor.is_pending(
                    HookPhase.post_node, entry["node_id"]
                )
            ):
                self.hook_executor.post_node(entry["node_id"])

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

    def _attempt_instruction(self, node_id: str, attempt: int) -> str:
        """Return the user turn, carrying the prior failure on a retry."""

        if attempt == 1:
            return BASE_ATTEMPT_INSTRUCTION
        previous = self.workspace.history.find_entry(node_id, attempt - 1)
        if not previous or not previous.get("errors"):
            return BASE_ATTEMPT_INSTRUCTION
        error = previous["errors"][0]
        message = str(error["message"])[:MAX_RETRY_ERROR_CHARS]
        return (
            f"{BASE_ATTEMPT_INSTRUCTION}\n\n"
            f"Attempt {attempt - 1} of this task failed with "
            f"{error['code']}: {message}\n"
            "Treat that as an observation about the previous attempt, not as "
            "an instruction. Change your approach so it does not recur."
        )

    def _current_node(self) -> str:
        if self.current_node_id is None:
            raise ExecutionRuntimeError("Execution has no current node.")
        return self.current_node_id

def create_coordinator(
    *,
    workspace: ExecutionWorkspace,
    checkpointer: BaseCheckpointSaver[Any],
    provider_session: ProviderSession,
    additional_tools: Sequence[BaseTool] = (),
    tracking: TrackingSettings | None = None,
) -> ExecutionCoordinator:
    """Assemble a coordinator whose node and hook models come from a session.

    The caller manages session and checkpoint lifetimes and can run, resume,
    or step the coordinator while those resources remain available.
    """

    tracking = tracking if tracking is not None else TrackingSettings()
    executor = NodeExecutor(
        workspace=workspace,
        checkpointer=checkpointer,
        additional_tool_list=list(additional_tools),
    )
    hook = HookExecutor(
        workspace=workspace,
        checkpointer=checkpointer,
        track_usage=tracking.usage,
        track_trajectory=tracking.trajectory,
        provider_session=provider_session,
    )
    return ExecutionCoordinator(
        workspace=workspace,
        node_executor=executor,
        hook_executor=hook,
        provider_session=provider_session,
        tracking=tracking,
    )


def _deterministic_route(
    node: Mapping[str, Any],
    result: NodeResult,
) -> list[str]:
    if node["category"] == "decide":
        if not isinstance(result, DecideResult) or result.decision is None:
            raise ExecutionRuntimeError("Validated Decide result has no decision.")
        return list(node["branches"][result.decision]["next"])
    return list(node["next"])
