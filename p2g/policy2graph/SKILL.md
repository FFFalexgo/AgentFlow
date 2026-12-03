---
name: policy2graph
description: Generate a current-schema executable policy graph package directly from one authoritative policy or SOP Markdown file. Use when asked to turn a policy, SOP, or procedure document into an executor graph, a graph.json package, or "policy2graph" output. The skill segments the policy, decomposes each segment into source-grounded executor nodes, and compiles directly to the executor contract.
---

# policy2graph — Policy to Executor Graph

Generate a current-schema executable policy graph package directly from one authoritative policy or SOP. The skill segments the policy, decomposes each segment into source-grounded nodes, authors executor-native routing and memory, and compiles directly to the executor package.

## Inputs

- One UTF-8 Markdown policy or SOP path. The content may be unorganized text with no reliable metadata.
- Optional: an output root (defaults to `./<policy_id>`), a `policy_id`/`graph_id` (derived from the policy title or file name when absent), and approved knowledge references.

## Output

An executor-loadable package plus non-runtime audit artifacts.

```text
<output_root>/package/
├── graph.json          # validates against schema/graph.schema.json and validate_graph()
├── memory.md           # one <execution_id> placeholder, graph id, predefined variables
├── overlay.json        # empty human-owned skeleton (guidance and skills to be filled by a human)
└── policy.md           # preserved source policy
<output_root>/artifacts/
├── prepare-context.json
├── authoring-plan.json
├── generation-report.json
└── graph-review.md
```

The executor never reads the audit artifacts; keep them outside `package/`.

## Workflow

1. Prepare: `python scripts/policy_graph.py prepare --policy <policy.md> [--output-root <dir>] [--policy-id <id>]`. Reads the policy without changing it, derives metadata, and records reviewed segment boundaries and text.
2. Read the reference resources in order:
   - `references/01-input-and-segmentation.md`
   - `references/02-semantic-decomposition.md`
   - `references/03-executor-node-lowering.md`
   - `references/04-routing-and-memory.md`
   - `references/05-validation-and-review.md`
3. Author a semantic plan that validates against `references/authoring-plan.schema.json`.
4. Compile: `python scripts/policy_graph.py compile --context <context.json> --plan <plan.json>`. Deterministically compiles the reviewed plan into the package (including `memory.md` from the plan's memory variables).
5. Validate: JSON Schema, `executor.validation.validate_graph()`, and `PolicyGraph.load()`.
6. Review: `python scripts/policy_graph.py render-review ...` renders the Mermaid route view and the node, Decide-branch, and memory-variable catalogs.

## Non-negotiable rules

- Never modify or overwrite the source policy, and never write outputs over an input path.
- Use only the three executor categories: `observe`, `process`, `decide`. Observe covers human-input requests; there is no separate human-input category.
- Author self-contained node prompts. Policy references are provenance, not a substitute for prompt content. Node agents have no runtime access to the source policy.
- Every Decide node has at least two outcome keys, and at least two outcomes must route differently (a different successor or a terminal path). A single-outcome unit, or a pass/fail check whose outcomes all continue to the same successor, is a Process node that records the valid/invalid finding — not a Decide.
- `decision` is a Decide-only routing selector, not a validity flag; Observe and Process result requirements record findings in the `summary` (optionally `reason_codes`) and must never ask for a `decision`. The runtime rejects an Observe or Process result that sets one.
- Entry nodes define independent paths that execute sequentially in declared order and must not converge. Every `next` (top-level or per-branch) holds zero or one node id, and a terminal path is an empty `next`. Fan-out is rejected by the runtime.
- Distinct predecessors within one entry path may converge on one node as an OR-merge. With no fan-out, only the selected branch reaches the merge. Resolve genuine fan-out by absorbing, serializing, or per-branch duplication when policy-faithful; otherwise stop with `needs_review`.
- Descriptive content that later nodes need goes into `memory.md` as predefined variables, selected by cross-node consumption, not by importance. Discrete case values an observe node captures for two or more later nodes are promoted to `runtime` variables (blank value, scoped by execution/document/subject); policy-defined constants become `static` variables. Do not flood `memory.md` with policy prose.
- Emit `overlay.json` only as an empty human-owned skeleton; never invent overlay guidance or skill bindings.
- Set `lifecycle_status` to `generated`; never mark output `reviewed` or `approved`.
- Leave `knowledge_refs` and `skills` empty unless approved, resolvable references are supplied.
- Default node control profile: `control_action` with `on_broken_workspace: fail`, `on_missing_input: retry`, `on_invalid_output: retry`, `on_error: needs_review`, and `max_attempts: 2` beside it. The prepare context carries this profile in `defaults.control`; `retry` repeats the node while attempts remain and then escalates to `needs_review`.
- PDDL-based structured-plan validation is out of scope for this version.

## Stopping conditions

Stop with `needs_review` when the policy contains unsupported cycles, requires genuine concurrency, has ambiguous source authority or identity, or lacks metadata that cannot be safely derived.

## Resources

- `scripts/policy_graph.py` — deterministic `prepare`, `compile`, `validate`, and `render-review` commands.
- `references/authoring-plan.schema.json` — closed contract for the semantic authoring plan.
- `references/01-input-and-segmentation.md` — input preflight, boundary proposal, and segmentation.
- `references/02-semantic-decomposition.md` — source-item coverage, direct node classification, and completeness.
- `references/03-executor-node-lowering.md` — the three categories, prompts, and result requirements.
- `references/04-routing-and-memory.md` — topology restrictions, outcomes, terminals, and memory ownership.
- `references/05-validation-and-review.md` — deterministic checks, semantic review, and the delivery gate.
