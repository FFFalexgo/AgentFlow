# 04 — Routing and Memory

> Routing and memory rules. This resource implements §4.8 and §4.10 of the plan. Read it with `03` (node authoring).

## Routing

- Every entry node exists and has no incoming route; every node is reachable from an entry node; no cycles.
- Every `next` (top-level or per-branch) holds **zero or one** node id. `next` is an array in the schema, but the runtime rejects more than one target (`fan_out_unsupported`). Treat it as 0-or-1.
- A node may receive incoming routes from multiple predecessors as an OR-merge when those predecessors belong to the same entry path. With no fan-out, only the predecessor on the selected branch executes before the merge. Independent entry paths must not converge.
- Terminal paths are an empty `next`. A Decide node whose reject outcome simply ends the path uses `"reject": { "next": [] }` — it is itself the terminal node; do not add a bare terminator node. Add a downstream node only when the outcome performs a real final action.
- Decide nodes expose **at least two** outcome keys with full descriptions, and at least two of those outcomes must route differently — to a different successor or a terminal path. A single-outcome unit, or a multi-outcome check whose outcomes all continue to the same successor, is a Process or Observe node whose result records the finding, not a Decide. The model returns a semantic outcome, never a target node id.

### Fan-out and branch-and-rejoin

When the authored node graph would fan out, apply in order: (1) absorb supporting work into one node; (2) serialize when the source permits either order; (3) duplicate a downstream operation per branch when policy-faithful and safe; (4) otherwise stop with `needs_review`. A Decide may route into condition-specific paths that rejoin a shared next step; this convergence is an OR-merge and does not run both paths. Record every serialization, duplication, merge, split, and material route change in `topology_transformations`.

### Canonical detailed-routing patterns

Use these forward-only shapes repeatedly:

```text
applicability Decide ─ applicable ─> focused action ─┐
					 └ not applicable ──────────────┴─> next applicability Decide

type Decide ─ type A ─> type-A action ─┐
			├ type B ─> type-B action ─┼─> next shared gate
			└ unsupported ─> review action/terminal ─┘

result Decide ─ result A ─> prepare-A Process ─┐
			  └ result B ─> prepare-B Process ─┴─> destination Decide ─> destination action
```

Serialize independent applicability gates when more than one may apply. A skip branch advances to the next gate; it does not skip the entire review chain. Use OR-merges only after branch-specific work is complete.

Do not route backward to re-check an alternate document or repeat a review; cycles are unsupported. Collect candidates first or add a forward-only alternate-candidate action, then continue to the shared next gate.

A Process must not choose a later successor implicitly in prose. If its result determines whether another review runs, which result action runs, or which destination is selected, insert a Decide at that boundary.

## Memory ownership

Place information by its owner:

- Case files and live inputs → the executor input directory at runtime, not the plan.
- Reusable policy-defined values → `memory.json` `static` predefined variables.
- Discrete case values an observe node captures that two or more later nodes consume → `memory.json` `runtime` predefined variables (blank value, populated at execution).
- Temporary or one-run notes → agent working memory, not predefined variables.
- A node's own transient outcome (summary, disposition, reason codes, retries, routing) → executor node history, not memory.
- Static rules needed to execute one node → that node's `prompt` and `result_requirement`.

## Memory variable selection

A value becomes a predefined variable only when all four hold:

1. **Cross-node reuse** — consumed by a node other than the one defining it, or by two or more nodes (recorded in `consuming_node_ids`). A value used by exactly one node is inlined into that node's prompt.
2. **Discrete named value** — a scalar or short enumerable list, not narrative prose.
3. **Not owned by another channel** — not a case input, retry, path, or document handle, and not a node's transient outcome (summary, disposition, reason codes, routing), which node history owns. A discrete case value that an observe node captures for two or more later nodes is **not** excluded here: it is shared runtime state and belongs in `memory.json` as a `runtime` variable, not merely in node history.
4. **Gates execution** — a consuming node would behave incorrectly without it and cannot re-derive it from its own prompt.

Two kinds:

- `static` — carries a pre-filled `value` from the policy (thresholds, codes, reference lists, definitions); the agent may not change definition or scope.
- `runtime` — leaves the value blank for the executing agent, whether a value computed at runtime or a discrete case value an observe node captures for later nodes. Give it an explicit `scope` (execution, document ID, or subject ID) and list every downstream consumer in `consuming_node_ids`. See the document-indexed `year_to_date_ei` example in `schema/MEMORY.md`.

Every variable declares a `type`: `dict`, `list`, `str`, `int`, `float`, or `bool`. The executor rejects a value that does not match it, and updates a `dict` variable field by field while replacing every other type whole. A `static` variable's `value` is a string, so its `type` is `str`.

An observe node that captures such shared values keeps its `node` disposition; the `runtime` variables it feeds are recorded alongside it in `memory_variables` and do not need a separate source item. A value with zero downstream consumers is not a variable — drop it or keep it only in a descriptive segment.
