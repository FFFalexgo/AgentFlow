"""Publish Smart Dispute domain outputs into predefined memory variables."""

import json
import re

from jsonschema import Draft202012Validator

from executor.hook.hook import HookError, HookResult, NodeHook


class PersistDisputeResults(NodeHook):
    """Validate a completed node's domain output and replace its memory values."""

    def attempt(self) -> HookResult:
        """Return a memory replacement without changing routing or node history."""
        if self.phase != "post_node" or self.node_result is None:
            raise HookError("Dispute persistence requires a completed node.")
        schema = self.workspace.graph.output_schema(self.node_id)
        if not schema or not schema.get("properties"):
            raise HookError("Dispute persistence requires a domain output schema.")
        values = dict(self.node_result["structured_result"])
        # The executor omits nulls when serializing accepted node results.
        for name in schema.get("required", []):
            if "null" in schema["properties"][name].get("type", []):
                values.setdefault(name, None)
        Draft202012Validator(schema).validate(values)

        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        for name in schema["properties"]:
            if name not in values:
                continue
            pattern = (
                rf"(^### `{re.escape(name)}`\n\n"
                r"Definition: [^\n]+\n\nScope: [^\n]+\n\nValue:\n\n)"
                r".*?(?=\n\n### |\n\n## |\Z)"
            )
            value = json.dumps(values[name], ensure_ascii=False)
            memory, count = re.subn(
                pattern,
                lambda match: match[1] + value,
                memory,
                flags=re.MULTILINE | re.DOTALL,
            )
            if count != 1:
                raise HookError(f"Expected one predefined variable: {name}.")

        return HookResult(
            summary=f"Published domain values from {self.node_id}.",
            memory=memory,
        )
