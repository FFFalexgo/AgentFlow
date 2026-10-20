"""Shared executor type contracts."""

from typing import Literal

ExecutorType = Literal["no_llm", "deepagent", "reactagent"]
HookPhase = Literal["pre_run", "post_run", "pre_node", "post_node"]
MemoryFormat = Literal["json", "md"]

__all__ = ["ExecutorType", "HookPhase", "MemoryFormat"]
