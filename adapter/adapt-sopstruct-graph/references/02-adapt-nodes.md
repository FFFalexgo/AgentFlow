# Adapt nodes

## Objective

Create current-schema node content from the reconciled policy operations.

## Category rules

- Use `observe` when the primary result is acquired facts or evidence.
- Use `process` when the primary result is a transformation, artifact, communication, system change, or completed operation.
- Use `decide` when the primary result is one bounded semantic outcome selected by applying policy criteria.

Classify the complete executable unit, not each verb. Absorb supporting observation or processing into a Decide node when it does not require independent execution. Reuse of an observed or calculated value does not by itself require a separate node.

## Field rules

- `title`: use a short reader-facing operation name.
- `prompt`: preserve all executable source requirements needed by the node. Remove legacy runtime-engine instructions that are not policy requirements.
- `result_requirement`: state what the semantic result must retain. For Decide nodes, name the allowed outcome meanings and require the evidence and calculation used.
- `segment_id`: use the exact ID from `context.segment_catalog` that contains the mapped legacy source node. This records node origin. Do not infer a different segment from topical similarity.
- `policy_segment_ids`: list every segment containing policy material that governs the node. Include the node's origin `segment_id`. A node may cite an additional segment when its executable rule genuinely depends on policy material there.
- `knowledge_refs`: preserve only references that resolve to approved supporting knowledge. Leave unresolved labels out and report them as warnings.
- `skills`: include only explicitly approved skill references. Do not infer a skill from an action verb.
- `control`: omit it to use the plan's declared default, or override it explicitly when the source requires different behavior.

Do not copy `static_prompt` into `prompt`. Derive the graph prompt from the authoritative policy. The compiler preserves mapped legacy `static_prompt` content verbatim as node guidance in the graph-bound overlay.

## Structural guidance

- Remove a legacy Knowledge node when it only summarizes the source.
- Remove a legacy node that describes a rule that must not execute.
- Preserve a legacy node ID for a retained operation unless splitting or merging requires a clearer stable ID.
- Do not copy legacy `inputs`, `outputs`, accumulators, interaction hints, or optimization flags into unsupported target fields.
- Record source-node mappings in `source_node_ids`; these mappings belong to the conversion report, not the target graph.
- Do not merge legacy nodes from different segments into one target node. Such a merge requires review and a revised source decomposition.
