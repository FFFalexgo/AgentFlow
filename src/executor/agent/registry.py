"""Registry mapping each executor_type to its agent-build function."""

from collections.abc import Callable
from typing import Any, Literal

from executor.agent.deepagent import build_deepagent
from executor.agent.no_llm import build_no_llm
from executor.agent.reactagent import build_reactagent

ExecutorType = Literal["no_llm", "deepagent", "reactagent"]

DEFAULT_EXECUTOR_TYPE: ExecutorType = "deepagent"

# A build function's compiled agent only needs to support `.invoke(...)`.
AgentBuilder = Callable[..., Any]

# Each build function lives with its own executor_type implementation (a
# sibling package) and constructs the compiled agent for one node attempt
# from the shared context `NodeExecutor` passes it.
AGENT_BUILDERS: dict[ExecutorType, AgentBuilder] = {
    "no_llm": build_no_llm,
    "deepagent": build_deepagent,
    "reactagent": build_reactagent,
}
