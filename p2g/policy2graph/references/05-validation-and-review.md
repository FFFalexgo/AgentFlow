# 05 — Validation and Review

> Validation and review rules. This resource implements §4.11 of the plan. The `compile`, `validate`, and `render-review` commands enforce and render most of these deterministically.

## Source coverage validation

- Source-item ids are unique and each cites an existing segment.
- Every substantive source item has a disposition.
- Every `node`-disposition source item is cited by at least one node and quoted verbatim in its prompt.
- Every `info` item names valid consumers and is quoted verbatim in every consumer prompt.
- Every node cites at least one source item.
- Every excluded source item records a reason.

Typed-dataflow, initial-state, goal-state, and PDDL-based structured-plan checks are out of scope for this version.

## Executor graph validation

- JSON Schema shape and `executor.validation.validate_graph()` topology rules.
- Every `policy_refs.segment_id` resolves to a declared segment and `source_id` to a declared source.
- Every non-empty skill binding is resolvable.
- Prompts, result requirements, categories, and Decide outcomes remain source-grounded.
- Every target node has a valid Draft 2020-12 `output_schema` compatible with its category and branch keys.

## Package validation

- `overlay.json` contains the generated `output_schema` for every graph node and is bound to the exact graph hash.
- The package loads through `PolicyGraph.load()`.
- No generated artifact overwrote the source, and the package contains only supported files.

## Review

Render the Mermaid route view and node and Decide-branch catalogs, and record warnings, transformations, schema coverage, and validation outcomes in the generation report.
