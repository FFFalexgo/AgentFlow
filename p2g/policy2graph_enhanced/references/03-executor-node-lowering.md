# 03 — Executor Node Lowering

> Node authoring rules. This resource implements §4.7 and §4.9 of the plan. Read it with `02` (classification) and `04` (routing and memory).

Each target node in the authoring plan carries authoring fields (`node_id`, `segment_id`, `source_item_ids`) plus the executor node fields below. The compiler drops the authoring fields and keeps only the executor fields.

## Required node fields

- `title` — a concise, reader-facing operation name.
- `category` — `observe`, `process`, or `decide`.
- `prompt` — a complete, self-contained instruction grounded in the policy. The node agent has no access to the source policy, so the prompt must contain everything needed to execute the node. Policy references are provenance, not a substitute for prompt content.
- `result_requirement` — the semantic result the node must return.
- `policy_refs` — at least one `{ source_id, segment_id, block_refs }`; `source_id` and `segment_id` resolve to declared entries, and `block_refs` lists the registered policy blocks the node implements (see `06` Part B).
- `knowledge_refs` — empty unless approved, resolvable references are supplied.
- `skills` — empty unless approved, resolvable bindings are supplied.
- `next` for Observe/Process, or `branches` for Decide (see `04`).

## Result requirements by category

`decision` is a **Decide-only routing selector**: it must equal one of the node's branch keys and it chooses the successor. It is not a validity flag or a general result field. The runtime **rejects** an Observe or Process result that sets `decision` (`validate_node_result` in `executor.validation`). A valid/invalid or pass/fail finding is therefore reported in the `summary` (optionally tagged with `reason_codes`), never in `decision`. Do not phrase an Observe or Process result requirement in a way that asks for a decision, a verdict field, or a single-word status token.

- **Observe** — require a summary and at least one evidence reference. The runtime rejects a successful Observe result without `evidence_refs`, so state the evidence the node must cite. Do not request a `decision`; record any finding in the summary.
- **Process** — require a summary of the produced work; evidence and reason codes are optional. A check that records a valid/invalid or pass/fail finding without changing routing is a Process node; state that the summary must report the finding, and do not request a `decision`.
- **Decide** — require a summary, at least one evidence reference, and a bounded `decision` equal to one branch key. The runtime rejects a successful Decide result without evidence. Author a Decide only when outcomes route differently (see `04`); a pass/fail finding that does not change routing is a Process node, not a Decide.

## Focused-node requirements

- A Decide prompt asks one bounded routing question. Its branch keys describe semantic policy outcomes, not target node ids.
- An Observe or Process prompt performs one focused acquisition or action. Several checks may remain together when they apply to one object and always execute together.
- Gate optional work before its action. Prefer `assess_<subject>_applicability` → `review_<subject>` → next gate over a Process prompt that says "when applicable ... otherwise state why."
- Gate type-specific work before its actions. Prefer one type Decide with separate type-review successors over one Process containing unrelated instructions for each document or authority type.
- Separate policy decisions that have different owners or evidence. In particular, final result selection and destination/queue selection are separate Decide nodes when the policy defines them independently.
- Do not create a generic final Process that says "select the result and route." Selection belongs in Decide nodes; result preparation or submission-ready formatting belongs in focused Process successors.

Revisit a Process node when its prompt contains multiple independent `when`, `if`, `unless`, or `for <type>` clauses. Each clause is a decision candidate. It may stay in the Process only when it changes the recorded finding but not the successor work.

## Grounding and references

- Author the prompt directly from the authoritative policy. Do not defer instruction detail to `policy_refs`.
- Cite the `source_item_ids` the node is grounded in; every `node`-disposition source item must be cited by at least one node.
- Bind a `skill` only when it is approved and resolvable; otherwise leave `skills` empty and let the human overlay add bindings later.
- Reusable values a node needs at runtime come from `memory.json` predefined variables (see `04`), not from the source policy.
