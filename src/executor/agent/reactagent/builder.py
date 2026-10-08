"""LangChain agent construction for the "reactagent" executor_type."""

from typing import TYPE_CHECKING, Any

from langchain.agents import create_agent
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
    **_: Any,
) -> Any:
    """Construct the simplest ReAct agent for one node attempt.

    # TODO: to be implemented — no checkpointer, memory, or workspace/skill
    # permissions wired yet, unlike `build_deepagent`.
    """

    return create_agent(
        model=model,
        tools=tools,
        prompt=system_prompt,
    )
