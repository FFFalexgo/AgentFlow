"""Publish validated referral-abuse node outputs through shared memory."""

import json

from jsonschema import Draft202012Validator

from executor.hook.hook import HookError, HookResult, NodeHook
from executor.middleware.memory import MemoryDocumentUpdate


class PersistReferralResults(NodeHook):
    """Rebuild the package-owned memory section from completed node results."""

    def attempt(self) -> HookResult:
        """Validate domain outputs and return a deterministic memory replacement."""
        if self.phase != "post_node" or self.node_result is None:
            raise HookError("Referral result persistence requires a completed node.")

        result = self.node_result
        if result is None:
            raise HookError("Referral result persistence requires a node result.")
        schema = self.workspace.graph.output_schema(self.node_id)
        required_nullable = {
            name
            for name in schema["required"]
            if "null" in schema["properties"][name].get("type", [])
        }
        values = {
            name: value
            for name, value in result["structured_result"].items()
            if value is not None or name in required_nullable
        }
        Draft202012Validator(schema).validate(values)
        evidence = result["evidence_refs"]
        note = (
            f"**{self.node_id}**\n\n"
            f"```json\n{json.dumps(values, indent=2, ensure_ascii=False)}\n```\n\n"
            f"Evidence: {json.dumps(evidence, ensure_ascii=False)}"
        )

        return HookResult(
            summary=f"Persisted validated referral results through {self.node_id}.",
            memory=MemoryDocumentUpdate(append_notes=note),
        )
