# Reconcile the legacy graph with the policy

## Objective

Create a source-grounded disposition for every legacy node before adapting any target fields.

## Rules

1. Treat `policy.md` as authoritative.
2. Treat the legacy graph as a proposed decomposition and topology.
3. Read `context.policy.text` as natural language. Do not assume its header is YAML, key-value metadata, or any fixed Markdown structure.
4. Use `context.segment_catalog` to identify the exact SOPStruct segment containing each legacy node.
5. Compare the legacy description, category, references, edge conditions, and declared outputs with the policy text associated with that segment. Treat `static_prompt` separately as human-authored overlay guidance.
6. Classify each legacy node as:
   - retain;
   - remove because it is descriptive, duplicated, obsolete, or non-executable;
   - split because it contains independently governed operations;
   - merge because several legacy nodes express one inseparable operation; or
   - needs review because the evidence is insufficient.
7. Record policy-versus-legacy conflicts in `source_corrections` using the applicable segment ID.
8. Do not preserve unsupported legacy content merely because its validation block reports full coverage.
9. Do not rewrite or source-reconcile `static_prompt`; the compiler copies it verbatim into the overlay for each mapped target node.

## Common legacy issues

- Knowledge summaries represented as executable nodes.
- Configuration statements such as removing a check represented as runtime operations.
- Failure severity changed or broadened relative to the source.
- Generic accumulator outputs such as `results_after_*`.
- Terminal action nodes that only restate a preceding decision outcome.
- Conditional meanings stored only in edge prose.
- External-reference labels that are not stable reference identifiers.

## Required result

Every legacy node ID must appear in either a target node's `source_node_ids` or `removed_nodes`. Do not proceed while any legacy node remains unaccounted for.
