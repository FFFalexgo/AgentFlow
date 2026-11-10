"""No-op construction for the "no_llm" executor_type."""

from typing import TYPE_CHECKING, Any

from langchain_core.runnables import RunnableLambda

from executor.types import ExecutionStatus, HookPhase
from executor.utils import format_hook_id
from executor.workspace import ExecutionWorkspace

NO_LLM_SUMMARY = "No agent was invoked; this node runs without an LLM."

if TYPE_CHECKING:
    from executor.node import NodeExecutionSpec


def _pre_node_result(workspace: ExecutionWorkspace, node_id: str) -> dict[str, Any] | None:
    """Return the latest completed pre_node hook result for one node, or None."""

    results = [
        entry["result"]
        for entry in workspace.history.hook_entries
        if entry["phase"] == HookPhase.pre_node
        and entry["node_id"] == node_id
        and entry["status"] == ExecutionStatus.completed
    ]
    return results[-1] if results else None

def build_no_llm(
    *,
    workspace: ExecutionWorkspace,
    node: "NodeExecutionSpec",
    **_: Any,
) -> Any:
    """Build an agent that returns its pre_node hook's result without a model.

    Matches the `.invoke(messages_mapping, config=...) -> mapping` contract
    `NodeExecutor.run_attempt()` expects from every executor_type's agent.
    """

    hook_id = format_hook_id(HookPhase.pre_node, node.node_id)
    is_decide = node.node["category"] == "decide"

    def _invoke(_input: Any) -> dict[str, Any]:
        hook_result = _pre_node_result(workspace, node.node_id) or {}
        # The hook attempt is the only evidence a no_llm result has.
        fields: dict[str, Any] = {
            "summary": hook_result.get("summary", NO_LLM_SUMMARY),
            "evidence_refs": [hook_id] if hook_result else [],
        }
        if is_decide:
            decision = hook_result.get("decision")
            if decision is None:
                raise ValueError(
                    f"Decide node {node.node_id!r} needs a decision from its pre_node hook."
                )
            fields["decision"] = decision
        if node.output_schema is not None:
            structured_result = hook_result.get("structured_result")
            if structured_result is None:
                raise ValueError(
                    f"No-LLM node {node.node_id!r} needs a structured_result from its pre_node hook."
                )
            fields["structured_result"] = structured_result
        return {"messages": [], "structured_response": node.result_model(**fields)}

    return RunnableLambda(_invoke)
