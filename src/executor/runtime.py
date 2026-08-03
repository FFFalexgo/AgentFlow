"""Deterministic execution loop for policy graph node attempts."""

from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from langchain_aws import ChatBedrockConverse

from aws.bedrock import create_bedrock_client
from aws.settings import (
    AWSConfigurationError,
    load_aws_settings,
    load_bedrock_model_ids,
)
from executor.agent.deepagent import NodeExecutor
from executor.graph import PolicyGraph
from executor.node import NodeExecutionSpec, NodeExecutionSpecError, NodeResult
from executor.validation import validate_node_result
from executor.workspace import ExecutionWorkspace

ExecutionStatus = Literal[
    "completed",
    "failed",
    "blocked",
    "needs_review",
]


class ExecutionRuntimeError(RuntimeError):
    """Raised when execution state cannot be reconstructed safely."""


class ExecutionCoordinator:
    """Execute one workspace directly from its graph and finalized history."""

    def __init__(self, *, workspace: ExecutionWorkspace) -> None:
        try:
            model_id = load_bedrock_model_ids()["executor"]
        except KeyError as error:
            raise AWSConfigurationError(
                "Bedrock model configuration requires [agents.executor]."
            ) from error
        if not model_id or not model_id.strip():
            raise AWSConfigurationError(
                "Agent 'executor' requires a model_id before execution."
            )
        model_id = model_id.strip()
        client = create_bedrock_client(load_aws_settings())
        model = ChatBedrockConverse(
            model=model_id,
            client=client,
            bedrock_client=client,
        )
        self.workspace = workspace
        self.model_id = model_id
        self.node_executor = NodeExecutor(
            workspace=workspace,
            model=model,
            profile_key="amazon_bedrock",
        )
        self.entry_index = 0
        self.current_node_id: str | None = None
        self.attempts: dict[str, int] = {}
        self.status: ExecutionStatus | None = None

    def run(self) -> ExecutionStatus:
        """Execute a new workspace with empty finalized history."""

        if self.workspace.history.entries:
            raise ExecutionRuntimeError(
                "A new execution requires empty history; use resume()."
            )
        self.entry_index = 0
        self.current_node_id = self.workspace.graph.entry_nodes[0]
        self.attempts = {}
        self.status = None
        return self._continue_execution()

    def resume(self) -> ExecutionStatus:
        """Resume by reconstructing position from finalized history."""

        self._rebuild_from_history()
        if self.status is not None:
            return self.status

        node_id = self._current_node()
        attempt = self.attempts.get(node_id, 0) + 1
        if self.node_executor.has_attempt_checkpoint(node_id, attempt):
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
            return self.status
        return self._continue_execution()

    def _continue_execution(self) -> ExecutionStatus:
        while self.status is None:
            if self.current_node_id is None:
                self.status = "completed"
                break
            self._run_current_node()
        return self.status

    def _run_current_node(self) -> None:
        node_id = self._current_node()
        node = self.workspace.graph.node(node_id)
        attempt = self.attempts.get(node_id, 0) + 1
        self.attempts[node_id] = attempt
        started_at = datetime.now(timezone.utc)

        try:
            spec = NodeExecutionSpec(
                workspace=self.workspace,
                node_id=node_id,
            )
        except NodeExecutionSpecError as error:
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
            return

        try:
            raw = self.node_executor.run_attempt(
                node=spec,
                attempt=attempt,
                messages=(
                    {
                        "role": "user",
                        "content": (
                            "Execute the current node using the available "
                            "workspace evidence."
                        ),
                    },
                ),
            )
        except Exception as error:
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
            return

        try:
            if not isinstance(raw, Mapping):
                raise ValueError(
                    "Deep Agent response must be a mapping containing "
                    "structured_response."
                )
            result = NodeResult.model_validate(raw["structured_response"])
            if "missing_input" in result.reason_codes:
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
                return
            validate_node_result(result, node)
        except (KeyError, TypeError, ValueError) as error:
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
            return

        next_nodes = _deterministic_route(node, result)
        completed_at = datetime.now(timezone.utc)
        self.workspace.history.append(
            {
                "node_id": node_id,
                "attempt": attempt,
                "category": node["category"],
                "status": "completed",
                "started_at": started_at.isoformat(),
                "completed_at": completed_at.isoformat(),
                "result": result.model_dump(exclude_none=True),
                "next_nodes": next_nodes,
                "agent_record": self._agent_record(),
                "skill_calls": [],
                "tool_calls": [],
                "errors": [],
                "approvals": [],
            }
        )
        self._advance(next_nodes)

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

        self.workspace.history.append(
            {
                "node_id": node_id,
                "attempt": attempt,
                "category": node["category"],
                "status": history_status,
                "started_at": started_at.isoformat(),
                "completed_at": completed_at.isoformat(),
                "result": None,
                "next_nodes": [],
                "agent_record": (
                    self._agent_record() if agent_invoked else None
                ),
                "skill_calls": [],
                "tool_calls": [],
                "errors": [
                    {
                        "code": error_code,
                        "message": error_message or error_code,
                        "at": completed_at.isoformat(),
                        "retryable": retry,
                    }
                ],
                "approvals": [],
            }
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
            "model": self.model_id,
            "reasoning_effort": "unspecified",
        }


def resume_execution(
    *,
    policy_package_root: Path,
    workspace_root: Path,
    execution_id: str,
    skill_directories: Mapping[str, Path] | None = None,
) -> ExecutionStatus:
    """Reconstruct the original workspace and resume from its history."""

    graph = PolicyGraph.load(policy_package_root)
    workspace = ExecutionWorkspace.load(
        workspace_root,
        execution_id=execution_id,
        graph=graph,
        skill_directories=skill_directories,
    )
    return ExecutionCoordinator(workspace=workspace).resume()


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
    if error_code == "invalid_output":
        return "on_invalid_output"
    return "on_error"
