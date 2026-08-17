---
name: policy2graph
description: Generate a current-schema executable policy graph package directly from one authoritative policy or SOP Markdown file. Use when asked to turn a policy, SOP, or procedure document into an executor graph, graph.json package, or policy2graph output.
---

# policy2graph — Policy to Executor Graph

Generate an executor-loadable graph package from one authoritative policy. Preserve source wording, keep runtime routing deterministic, and create an explicit output contract for every executable node.

## Inputs

- One UTF-8 Markdown policy or SOP path.
- Optional output root, policy/graph identifier, and approved knowledge references.

## Output

```text
<output_root>/package/
├── graph.json
├── overlay.json        # generated per-node output schemas; human additions remain optional
└── policy.md           # unchanged source policy
<output_root>/artifacts/
├── prepare-context.json
├── authoring-plan.json
├── generation-report.json
└── graph-review.md
```

Runtime cross-node values are executor-owned dynamic `runtime-state.json` data. P2G does not generate fixed memory keys or a memory template.

## Workflow

1. Run `python scripts/policy_graph.py prepare --policy <policy.md> [--output-root <dir>] [--policy-id <id>]`.
2. Read these resources in order:
   - `references/01-input-and-segmentation.md`
   - `references/02-semantic-decomposition.md`
   - `references/03-executor-node-lowering.md`
   - `references/04-routing-and-memory.md`
   - `references/05-validation-and-review.md`
3. Author a plan conforming to `references/authoring-plan.schema.json`.
4. Run `python scripts/policy_graph.py compile --context <context.json> --plan <plan.json>`.
5. Validate the package and render its review artifact.

## Non-negotiable rules

- Never modify the source policy or write outputs over it.
- Use only executable categories `observe`, `process`, and `decide`.
- Copy every policy rule used by a node into that node's `prompt` verbatim. Put minimal execution framing around quoted text, but never paraphrase, summarize, normalize, or strengthen normative Policy wording.
- Treat definitions, constants, tables, exceptions, and other non-executable clauses needed by executable nodes as `info` source items. An Info item is authoring-time structure, not a runtime graph node: list every consuming node and copy its exact source text into each consumer prompt. Do not create node dependencies or runtime model calls for Info items.
- Make every executable node independently runnable from its prompt, injected runtime state, and allowed tools. `policy_refs` provide provenance only.
- Generate one Draft 2020-12 `output_schema` for every target node from the node's cited Policy text, category, result requirement, and Decide branches. The schema describes the complete `NodeResult` JSON object, not free-form text.
- Keep output schemas compatible with the fixed fields `summary`, optional Decide-only `outcome`, `evidence_refs`, `reason_codes`, and `state_updates`. Use exact Decide branch keys in the `outcome` enum. Describe stable policy-derived state fields; do not invent fields absent from the Policy or graph.
- Every Decide has at least two source-supported outcomes and at least two outcomes route differently. `outcome` is only a Decide routing selector.
- Every `next` contains zero or one node ID. Resolve unsupported fan-out/fan-in conservatively or stop and report the blocker without emitting a package.
- Leave knowledge and skills empty unless approved, resolvable references are supplied.
- Default control is `on_missing_input: fail`, `on_invalid_output: retry`, `on_error: fail`, `max_attempts: 2`.
- Set lifecycle status to `generated`, never reviewed or approved.

## Delivery gate

Do not deliver a package unless compilation verifies verbatim Policy inclusion, all Info consumers, every output schema, graph topology, overlay binding, and `PolicyGraph.load()`.

## Resources

- `scripts/policy_graph.py` — deterministic prepare, compile, validate, and review commands.
- `references/authoring-plan.schema.json` — closed semantic-plan contract.
- `references/02-semantic-decomposition.md` — source coverage and Info-item handling.
- `references/03-executor-node-lowering.md` — verbatim prompts and output schemas.
- `references/04-routing-and-memory.md` — routing and runtime-state transport.
- `references/05-validation-and-review.md` — validation and delivery gate.
