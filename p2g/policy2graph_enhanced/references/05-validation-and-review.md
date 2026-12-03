# 05 — Validation and Review

> Validation and review rules. This resource implements §4.11 of the plan. The `compile`, `validate`, and `render-review` commands enforce and render most of these deterministically.

## Source coverage validation

- Source-item ids are unique and each cites an existing segment.
- Every substantive source item has a disposition.
- Every `node`-disposition source item is cited by at least one node.
- Every node cites at least one source item.
- Every excluded source item records a reason.

Typed-dataflow, initial-state, goal-state, and PDDL-based structured-plan checks are out of scope for this version.

## Executor graph validation

- JSON Schema shape and `executor.validation.validate_graph()` topology rules.
- Every `policy_refs.segment_id` resolves to a declared segment and `source_id` to a declared source.
- Every `policy_refs` entry has `block_refs` that exist in a `ready` registry built from the same policy bytes, identity, and version. Each list is in source order, has no duplicates, and includes at least one task block. Check every entry in `block_registry.unreferenced_task_blocks` against source-item dispositions (`06` Part C).
- Every non-empty skill binding is resolvable.
- Prompts, result requirements, categories, and Decide outcomes remain source-grounded.

## Decision-decomposition review

This semantic gate is mandatory even when deterministic validation passes:

- Re-scan every source condition, exception, applicability rule, type choice, result choice, and destination rule. Each route-changing rule resolves to a Decide and at least two different successor paths.
- Re-scan every Observe and Process prompt for `when`, `if`, `unless`, `except`, `only`, `otherwise`, type lists, result selection, or routing language. For each occurrence, confirm either that a preceding Decide gates it or that all findings intentionally continue to the same successor.
- Reject a Process that combines independently optional document families, scenarios, authorities, final results, or destinations.
- Reject a Decide that bundles independent questions with different evidence or branch maps.
- Confirm each applicable action branch rejoins at the first genuinely shared next gate and each skip branch advances only past the work it makes inapplicable.
- Confirm alternate-evidence handling is forward-only and introduces no cycle.
- Confirm final result selection and destination selection are separate when different policy rules govern them.
- Review node and Decide counts as diagnostics, not quotas. A large policy may legitimately produce many nodes; do not compress it merely to keep the graph small.

Use the `review_transaction_kyc_and_naaf` decomposition in `02` as the minimum comparison example: a similarly broad downstream Process should be split until its independent route-changing rules and focused actions are visible in the rendered branch catalog.

## Package validation

- `memory.json` contains exactly one `<execution_id>` placeholder and a Graph ID equal to `graph_metadata.graph_id`.
- The package loads through `PolicyGraph.load()`.
- No generated artifact overwrote the source, and the package contains only supported files.

## Review

Render the Mermaid route view and the node, Decide-branch, and memory-variable catalogs. Review the route view against the decision-decomposition gate above, then record warnings, transformations, and validation outcomes in the generation report.
