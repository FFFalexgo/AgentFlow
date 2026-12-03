# 03 — Executor Node Lowering

> Node authoring rules. This resource implements §4.7 and §4.9 of the plan. Read it with `02` (classification) and `04` (routing and memory).

Each target node in the authoring plan carries authoring fields (`node_id`, `segment_id`, `source_item_ids`) plus the executor node fields below. The compiler drops the authoring fields and keeps only the executor fields.

## Required node fields

- `title` — a concise, reader-facing operation name.
- `category` — `observe`, `process`, or `decide`.
- `prompt` — a complete, self-contained instruction grounded in the policy. The node agent has no access to the source policy, so the prompt must contain everything needed to execute the node. Policy references are provenance, not a substitute for prompt content.
- `result_requirement` — the semantic result the node must return.
- `policy_refs` — at least one `{ source_id, segment_id }`, both resolving to declared entries.
- `knowledge_refs` — empty unless approved, resolvable references are supplied.
- `skills` — empty unless approved, resolvable bindings are supplied.
- `control` — the node control object: `control_action` holding `on_broken_workspace`, `on_missing_input`, `on_invalid_output`, and `on_error`, plus `max_attempts` beside it. Each key allows only its own actions: `on_broken_workspace` accepts `needs_review` or `fail`; `on_missing_input` accepts `retry`, `block`, `needs_review`, or `fail`; `on_invalid_output` and `on_error` accept `retry`, `needs_review`, or `fail`. Use the profile in the prepare context's `defaults.control` unless the segment justifies otherwise.
- `next` for Observe/Process, or `branches` for Decide (see `04`).

## Result requirements by category

`decision` is a **Decide-only routing selector**: it must equal one of the node's branch keys and it chooses the successor. It is not a validity flag or a general result field. The runtime **rejects** an Observe or Process result that sets `decision` (`validate_node_result` in `executor.validation`). A valid/invalid or pass/fail finding is therefore reported in the `summary` (optionally tagged with `reason_codes`), never in `decision`. Do not phrase an Observe or Process result requirement in a way that asks for a decision, a verdict field, or a single-word status token.

- **Observe** — require a summary and at least one evidence reference. The runtime rejects a successful Observe result without `evidence_refs`, so state the evidence the node must cite. Do not request a `decision`; record any finding in the summary.
- **Process** — require a summary of the produced work; evidence and reason codes are optional. A check that records a valid/invalid or pass/fail finding without changing routing is a Process node; state that the summary must report the finding, and do not request a `decision`.
- **Decide** — require a summary, at least one evidence reference, and a bounded `decision` equal to one branch key. The runtime rejects a successful Decide result without evidence. Author a Decide only when outcomes route differently (see `04`); a pass/fail finding that does not change routing is a Process node, not a Decide.

## Grounding and references

- Author the prompt directly from the authoritative policy. Do not defer instruction detail to `policy_refs`.
- Cite the `source_item_ids` the node is grounded in; every `node`-disposition source item must be cited by at least one node.
- Bind a `skill` only when it is approved and resolvable; otherwise leave `skills` empty and let the human overlay add bindings later.
- Reusable values a node needs at runtime come from `memory.md` predefined variables (see `04`), not from the source policy.
