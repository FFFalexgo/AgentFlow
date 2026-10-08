"""Publish validated referral-abuse node outputs through shared memory."""

import json

from jsonschema import Draft202012Validator

from executor.hook.hook import HookError, HookResult, NodeHook


class PersistReferralResults(NodeHook):
    """Rebuild the package-owned memory section from completed node results."""

    def attempt(self) -> HookResult:
        """Validate domain outputs and return a deterministic memory replacement."""
        if self.phase != "post_node" or self.node_result is None:
            raise HookError("Referral result persistence requires a completed node.")

        marker = "<!-- referral-node-results -->"
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        sections = [memory.partition(marker)[0].rstrip(), marker]
        results = {
            entry["node_id"]: entry["result"]
            for entry in self.workspace.history.entries
            if entry["status"] == "completed"
        }
        for node_id, result in results.items():
            schema = self.workspace.graph.output_schema(node_id)
            values = dict(result["structured_result"])
            # Validated required nullable fields disappear in exclude_none dumps.
            for name in schema["required"]:
                if "null" in schema["properties"][name].get("type", []):
                    values.setdefault(name, None)
            Draft202012Validator(schema).validate(values)
            evidence = result["evidence_refs"]
            sections.append(
                f"**{node_id}**\n\n"
                f"```json\n{json.dumps(values, indent=2, ensure_ascii=False)}\n```\n\n"
                f"Evidence: {json.dumps(evidence, ensure_ascii=False)}"
            )

        return HookResult(
            summary=f"Persisted validated referral results through {self.node_id}.",
            memory="\n\n".join(sections) + "\n",
        )
