"""Lifecycle hook execution orchestration for one workspace."""

import importlib.util
import inspect
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver

from executor.hook_utils import format_hook_id
from executor.hook import GraphHook, Hook, HookError, HookResult, NodeHook
from executor.trajectory import build_trajectory, write_trajectory
from executor.utils import atomic_write_text
from executor.workspace import ExecutionWorkspace


def load_hook_class(
    snapshot_root: Path,
    class_reference: str,
    expected_base: type[Hook] = Hook,
) -> type[Hook]:
    """Load one concrete hook subclass from an audited source file."""

    path_text, _, symbol = class_reference.rpartition(":")
    path = snapshot_root / Path(*path_text.split("/"))
    if not path.is_file():
        raise HookError(
            "Hook source does not exist in the audit snapshot: "
            f"{path_text}"
        )

    module_name = f"_executor_hook_{symbol}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise HookError(f"Cannot load hook module: {path}")

    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    candidate = getattr(module, symbol, None)
    if (
        not isinstance(candidate, type)
        or not issubclass(candidate, expected_base)
        or inspect.isabstract(candidate)
    ):
        raise HookError(
            f"Hook class reference must name a concrete "
            f"{expected_base.__name__} subclass: {class_reference}"
        )
    return candidate


def apply_hook_result(
    workspace: ExecutionWorkspace,
    result: HookResult,
) -> None:
    """Apply a validated hook-requested memory replacement."""

    if result.memory is None:
        return
    atomic_write_text(workspace.memory_path, result.memory)


class HookExecutor:
    """Run configured graph-level and node-level hooks for one workspace."""

    def __init__(
        self,
        *,
        workspace: ExecutionWorkspace,
        model: BaseChatModel | None = None,
        model_id: str | None = None,
        profile_key: str | None = None,
        checkpointer: BaseCheckpointSaver[Any] | None = None,
        track_usage: bool = True,
        track_trajectory: bool = True,
    ) -> None:
        self.workspace = workspace
        self.model = model
        self.model_id = model_id
        self.profile_key = profile_key
        self.checkpointer = checkpointer
        self.track_usage = track_usage
        self.track_trajectory = track_trajectory
        self._current_hook_id: str | None = None

    @property
    def current_hook_id(self) -> str | None:
        """Return the identity of the hook currently executing."""

        return self._current_hook_id

    def pre_run(self) -> None:
        """Run the configured pre-run hook once."""

        self._run("pre_run")

    def post_run(self) -> None:
        """Run the configured post-run hook once."""

        self._run("post_run")

    def pre_node(self, node_id: str) -> None:
        """Run one node's pre-node hook before its first attempt."""

        self._run("pre_node", node_id=node_id)

    def post_node(self, node_id: str) -> None:
        """Run one node's post-node hook after a completed attempt."""

        self._run("post_node", node_id=node_id)

    def is_pending(self, phase: str, node_id: str | None = None) -> bool:
        """Return whether this hook slot is configured and not yet completed."""

        if self.workspace.graph.hook_class(phase, node_id) is None:
            return False
        return not any(
            entry["status"] == "completed"
            for entry in self.workspace.history.hook_entries
            if entry["phase"] == phase and entry["node_id"] == node_id
        )

    def _run(
        self,
        phase: str,
        *,
        node_id: str | None = None,
    ) -> None:
        if not self.is_pending(phase, node_id):
            return
        hook_class_reference = self.workspace.graph.hook_class(phase, node_id)
        entries = [
            entry
            for entry in self.workspace.history.hook_entries
            if entry["phase"] == phase and entry["node_id"] == node_id
        ]
        self._reject_late_pre_hook(phase, node_id)

        hook_id = format_hook_id(phase, node_id)
        max_attempts = self.workspace.graph.hook_max_attempts(phase, node_id)
        if len(entries) >= max_attempts:
            raise HookError(
                f"Lifecycle hook {hook_id!r} exceeded max_attempts "
                f"({max_attempts})."
            )

        node_attempt: int | None = None
        node_result: Mapping[str, Any] | None = None
        if phase == "post_node":
            node_entry = self.workspace.history.find_entry(
                str(node_id), 
                status="completed"
            )
            if node_entry is None:
                raise HookError(f"Node {node_id!r} has no completed attempt.")
            node_attempt = node_entry["attempt"]
            node_result = node_entry["result"]

        self._current_hook_id = hook_id
        attempt = len(entries) + 1
        hook: Hook | None = None
        entry: dict[str, Any] = {
            "phase": phase,
            "node_id": node_id,
            "node_attempt": node_attempt,
            "hook_class": hook_class_reference,
            "attempt": attempt,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "errors": [],
            "result": None,
            "agent_record": None,
        }
        if self.track_usage:
            entry["usage"] = None
        try:
            hook_class = load_hook_class(
                self.workspace.source_root,
                hook_class_reference,
                expected_base=GraphHook if node_id is None else NodeHook,
            )
            arguments: dict[str, Any] = {
                "phase": phase,
                "workspace": self.workspace,
                "attempt": attempt,
                "model": self.model,
                "model_id": self.model_id,
                "profile_key": self.profile_key,
                "checkpointer": self.checkpointer,
            }
            if node_id is not None:
                arguments = {
                    **arguments,
                    "node_id": node_id,
                    "node_attempt": node_attempt,
                    "node_result": node_result,
                }
            hook = hook_class(**arguments)
            result = HookResult.model_validate(hook.attempt())
            apply_hook_result(self.workspace, result)
        except Exception as error:
            self._current_hook_id = None
            entry["status"] = "failed"
            entry["completed_at"] = datetime.now(timezone.utc).isoformat()
            self._record_invocation(entry, hook, hook_id, attempt)
            entry["errors"] = [{
                "code": "hook_error",
                "message": str(error) or type(error).__name__,
                "at": entry["completed_at"],
                "retryable": True,
            }]
            self.workspace.history.append_hook(entry=entry)
            raise HookError(f"Lifecycle hook {hook_id!r} failed: {error}") from error

        self._current_hook_id = None
        entry["status"] = "completed"
        entry["completed_at"] = datetime.now(timezone.utc).isoformat()
        entry["result"] = result.model_dump()
        self._record_invocation(entry, hook, hook_id, attempt)
        self.workspace.history.append_hook(entry=entry)

    def _reject_late_pre_hook(self, phase: str, node_id: str | None) -> None:
        """Reject a pre hook whose guarded work has already happened."""

        if phase == "pre_run" and self.workspace.history.entries:
            raise HookError(
                "Cannot run a missing pre_run hook after graph nodes exist."
            )
        if phase == "pre_node" and any(
            entry["node_id"] == node_id
            for entry in self.workspace.history.entries
        ):
            raise HookError(
                f"Cannot run a missing pre_node hook after node {node_id!r} "
                "has attempts."
            )

    def _record_invocation(
        self,
        entry: dict[str, Any],
        hook: Hook | None,
        hook_id: str,
        attempt: int,
    ) -> None:
        """Record the model, usage, and trajectory a hook's agent produced."""

        if hook is None or not hook.agent_invoked:
            return
        entry["agent_record"] = self._agent_record(hook.model_id)
        if self.track_usage:
            entry["usage"] = hook.current_usage
        raw_messages = hook.raw_messages
        if not raw_messages:
            return
        write_trajectory(
            audit_directory=self.workspace.audit_directory,
            owner_id=hook_id,
            attempt=attempt,
            messages=raw_messages,
        )
        if self.track_trajectory:
            entry["trajectory"] = build_trajectory(raw_messages)

    @staticmethod
    def _agent_record(model_id: str) -> dict[str, str]:
        # TODO: reasoning_effort is hard-coded; unify with the node record by
        # sourcing a normalized value from ModelResolver / AgentModelConfig.
        return {
            "model": model_id,
            "reasoning_effort": "unspecified",
        }
