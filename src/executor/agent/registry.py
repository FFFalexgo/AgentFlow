"""Registry mapping each executor_type to its agent-build function."""

from collections.abc import Callable
from typing import Any

from executor.agent.deepagent import build_deepagent
from executor.agent.no_llm import build_no_llm
from executor.agent.reactagent import build_reactagent
from executor.types import ExecutorType

AgentBuilder = Callable[..., Any]

AGENT_BUILDERS: dict[ExecutorType, AgentBuilder] = {
    ExecutorType.no_llm: build_no_llm,
    ExecutorType.deepagent: build_deepagent,
    ExecutorType.reactagent: build_reactagent,
}
