"""No-op construction for the "no_llm" executor_type."""

from typing import TYPE_CHECKING, Any

from langchain_core.runnables import RunnableLambda

NO_LLM_SUMMARY = "No agent was invoked; this node runs without an LLM."

if TYPE_CHECKING:
    from executor.node import NodeExecutionSpec


def build_no_llm(*, node: "NodeExecutionSpec", **_: Any) -> Any:
    """Build an agent that does nothing and returns an empty structured result.

    Matches the `.invoke(messages_mapping, config=...) -> mapping` contract
    `NodeExecutor.run_attempt()` expects from every executor_type's agent.
    """

    result = node.result_model(summary=NO_LLM_SUMMARY)

    def _invoke(_input: Any) -> dict[str, Any]:
        return {"messages": [], "structured_response": result.model_dump()}

    return RunnableLambda(_invoke)
