"""Publish Smart Dispute domain outputs into predefined memory variables."""

from executor.hook.hook import HookError, HookResult, NodeHook
from executor.middleware.memory import MemoryDocumentUpdate, MemoryVariableUpdate


class PersistDisputeResults(NodeHook):
    """Publish a completed node's validated domain output to memory."""

    def attempt(self) -> HookResult:
        """Return typed memory updates without changing routing or node history."""
        if self.phase != "post_node" or self.node_result is None:
            raise HookError("Dispute persistence requires a completed node.")
        schema = self.workspace.graph.output_schema(self.node_id)
        if not schema or not schema.get("properties"):
            raise HookError("Dispute persistence requires a domain output schema.")
        structured_result = self.node_result.get("structured_result")
        if not isinstance(structured_result, dict):
            raise HookError("Dispute persistence requires a structured result.")
        # model_dump() fills omitted optional fields with None; only a required field's null is an answer.
        required_nullable = {
            name
            for name in schema.get("required", [])
            if "null" in schema["properties"][name].get("type", [])
        }
        predefined_variables = self.workspace.memory_store.read().predefined_variables
        unknown = sorted(set(schema["properties"]) - predefined_variables.keys())
        if unknown:
            raise HookError(
                "Dispute output schema references unknown predefined variables: "
                + ", ".join(unknown)
            )
        updates = {
            name: MemoryVariableUpdate(value=structured_result.get(name))
            for name in schema["properties"]
            if structured_result.get(name) is not None or name in required_nullable
        }

        return HookResult(
            summary=f"Published domain values from {self.node_id}.",
            memory=MemoryDocumentUpdate(
                predefined_variable_updates=updates,
            ),
        )
