"""Registry mapping each executor_type to its agent-build function."""

from collections.abc import Callable
from typing import Any

from executor.agent.deepagent import build_deepagent
from executor.agent.no_llm import build_no_llm
from executor.agent.reactagent import build_reactagent
from executor.settings import ExecutorType

AgentBuilder = Callable[..., Any]

AGENT_BUILDERS: dict[ExecutorType, AgentBuilder] = {
    "no_llm": build_no_llm,
    "deepagent": build_deepagent,
    "reactagent": build_reactagent,
}
