# 03 — Executor Node Lowering

Each target node carries authoring identifiers plus executor fields and one generated `output_schema`. The compiler removes authoring-only fields from `graph.json` and places the schema under `overlay.nodes.<node_id>.output_schema`.

## Prompt grounding

The node agent cannot read the source Policy. Its prompt must therefore be self-contained.

For every cited `node` source item and every assigned `info` item:

1. Copy the exact Policy text into the prompt.
2. Preserve punctuation, modal verbs, thresholds, exceptions, and defined terms.
3. Add only minimal operational framing that tells the agent what to do with the quoted text.
4. Never replace the quote with a paraphrase, interpretation, summary, or stronger/weaker rule.

`policy_refs` and source-item IDs are provenance; they do not replace quoted Policy content.

## Required node fields

- `title`, `category`, `prompt`, and `result_requirement`.
- `policy_refs`, `knowledge_refs`, `skills`, and `control`.
- `next` for Observe/Process or `branches` for Decide.
- `output_schema`: a valid Draft 2020-12 JSON Schema for the complete `NodeResult` object.

## NodeResult contract

The runtime first parses the fixed structured envelope and then validates the same object against the node schema:

```json
{
  "summary": "string",
  "outcome": "decide_branch_key only",
  "evidence_refs": ["string"],
  "reason_codes": ["identifier"],
  "state_updates": {"dynamic.key": "any JSON value"}
}
```

Generate the schema from the quoted Policy clauses, node category, result requirement, and route definitions:

- Require `summary`, `evidence_refs`, `reason_codes`, and `state_updates`.
- Observe requires at least one evidence reference and forbids `outcome`.
- Process forbids `outcome`; evidence may be empty.
- Decide requires evidence and `outcome`; set its enum to the exact branch keys.
- Constrain stable Policy-defined values, reason codes, arrays, and state-update properties where the source supports them.
- Permit dynamic state keys only when the Policy cannot determine them during authoring. Never invent a semantic field merely to make a schema look detailed.
- Set top-level `additionalProperties` to `false`; the fixed `NodeResult` envelope is closed.

Example Process schema:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "additionalProperties": false,
  "required": ["summary", "evidence_refs", "reason_codes", "state_updates"],
  "properties": {
    "summary": {"type": "string", "minLength": 1},
    "evidence_refs": {"type": "array", "items": {"type": "string"}, "uniqueItems": true},
    "reason_codes": {"type": "array", "items": {"type": "string"}, "uniqueItems": true},
    "state_updates": {"type": "object", "additionalProperties": true}
  }
}
```

The executor includes this schema in the node system prompt as the required output format and treats a nonconforming result as `invalid_output` under the node control policy.
