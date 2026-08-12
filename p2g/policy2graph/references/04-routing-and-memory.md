# 04 — Routing and Memory

> Routing and memory rules. This resource implements §4.8 and §4.10 of the plan. Read it with `03` (node authoring).

## Routing

- Every entry node exists and has no incoming route; every node is reachable from an entry node; no cycles.
- Every `next` (top-level or per-branch) holds **zero or one** node id. `next` is an array in the schema, but the runtime rejects more than one target (`fan_out_unsupported`). Treat it as 0-or-1.
- A node may not receive incoming routes from more than one distinct predecessor (`fan_in_unsupported`). Multiple branches of the **same** Decide node may target the same successor.
- Terminal paths are an empty `next`. A Decide node whose reject outcome simply ends the path uses `"reject": { "next": [] }` — it is itself the terminal node; do not add a bare terminator node. Add a downstream node only when the outcome performs a real final action.
- Decide nodes expose **at least two** outcome keys with full descriptions, and at least two of those outcomes must route differently — to a different successor or a terminal path. A single-outcome unit, or a multi-outcome check whose outcomes all continue to the same successor, is a Process or Observe node whose result records the finding, not a Decide. The model returns a semantic outcome, never a target node id.

### Fan-out, fan-in, and branch-and-rejoin

When the authored node graph would fan out, fan in, or converge, apply in order: (1) absorb supporting work into one node; (2) serialize when the source permits either order; (3) duplicate a downstream operation per branch when policy-faithful and safe; (4) otherwise stop with `needs_review`. The common case is a Decide that fans into condition-specific paths that rejoin a shared next step — duplicate the shared operation per branch, or stop with `needs_review`; never silently merge into a converging node. Record every serialization, duplication, merge, split, and material route change in `topology_transformations`.

## Memory ownership

Place information by its owner:

- Case files and live inputs → the executor input directory at runtime, not the plan.
- Reusable policy-defined values → `memory.md` `static` predefined variables.
- Discrete case values an observe node captures that at least one different downstream node consumes → `memory.md` `runtime` predefined variables (blank value, populated at execution).
- Temporary or one-run notes → agent working memory, not predefined variables.
- A node's own transient outcome (summary, disposition, reason codes, retries, routing) → executor node history, not memory.
- Static rules needed to execute one node → that node's `prompt` and `result_requirement`.

## Memory variable selection

A value becomes a predefined variable only when all four hold:

1. **Cross-node reuse** — a runtime value is consumed by at least one node other than the node that defines it, or a policy-defined static value is consumed by two or more nodes (record every consumer in `consuming_node_ids`). A runtime value produced and consumed only within one node, or a static value used by exactly one node, is inlined into that node's prompt.
2. **Discrete named value** — a scalar or short enumerable list, not narrative prose.
3. **Not owned by another channel** — not a case input, retry, path, or document handle, and not a node's transient outcome (summary, disposition, reason codes, routing), which node history owns. A discrete case value that an observe node captures for at least one different downstream node is **not** excluded here: it is shared runtime state and belongs in `memory.md` as a `runtime` variable, not merely in node history.
4. **Gates execution** — a consuming node would behave incorrectly without it and cannot re-derive it from its own prompt.

Two kinds:

- `static` — carries a pre-filled `value` from the policy (thresholds, codes, reference lists, definitions); the agent may not change definition or scope.
- `runtime` — leaves the value blank for the executing agent, whether a value computed at runtime or a discrete case value an observe node captures for later nodes. Give it an explicit `scope` (execution, document ID, or subject ID) and list every downstream consumer in `consuming_node_ids`. See the document-indexed `year_to_date_ei` example in `schema/MEMORY.md`.

An observe node that captures such shared values keeps its `node` disposition; the `runtime` variables it feeds are recorded alongside it in `memory_variables` and do not need a separate source item. A value with zero downstream consumers is not a variable — drop it or keep it only in a descriptive segment.
