"""Shared executor type contracts."""

from enum import StrEnum
from typing import Literal


class ExecutorType(StrEnum):
    """Agent runtime that executes one node."""

    no_llm = "no_llm"
    deepagent = "deepagent"
    reactagent = "reactagent"


class HookPhase(StrEnum):
    """Lifecycle slot at which a hook runs."""

    pre_run = "pre_run"
    post_run = "post_run"
    pre_node = "pre_node"
    post_node = "post_node"


class ExecutionStatus(StrEnum):
    """Status of a node attempt, hook attempt, or run."""

    completed = "completed"
    failed = "failed"
    blocked = "blocked"
    needs_review = "needs_review"


class ErrorCode(StrEnum):
    """Machine-readable codes recorded for a failed node or hook attempt."""

    broken_workspace = "broken_workspace"
    missing_input = "missing_input"
    invalid_output = "invalid_output"
    invocation_error = "invocation_error"
    provider_failure = "provider_failure"
    interrupted = "interrupted"
    hook_error = "hook_error"


MemoryFormat = Literal["json", "md"]

__all__ = ["ErrorCode", "ExecutionStatus", "ExecutorType", "HookPhase", "MemoryFormat"]
