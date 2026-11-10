"""LangChain agent construction for the "reactagent" executor_type."""

from typing import TYPE_CHECKING, Any
from collections.abc import Sequence

from langchain.agents import create_agent
from langchain.agents.middleware.types import AgentMiddleware
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool

if TYPE_CHECKING:
    from executor.node import NodeExecutionSpec


def build_reactagent(
    *,
    model: BaseChatModel,
    node: "NodeExecutionSpec",
    tools: list[BaseTool],
    system_prompt: str,
    middleware: Sequence[AgentMiddleware] = (),
    **_: Any,
) -> Any:
    """Construct the minimal ReAct placeholder for one node attempt.

    TODO: Wire result handling, checkpointer, memory, and workspace/skill
    permissions when this executor type is implemented.
    """

    return create_agent(
        model=model,
        tools=tools,
        middleware=list(middleware),
        system_prompt=system_prompt,
    )
