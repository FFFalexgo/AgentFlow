# 02 — Semantic Decomposition

> Detailed decomposition rules for the authoring workflow. This resource implements §4.6 and §4.9 of the plan. Read it after segmentation (`01`); author node prompts and routing with `03` and `04`.

There is no candidate or typed-dataflow layer. You go directly from segment text to a coverage ledger of source items and a set of executor nodes.

## Step 1 — Identify source items

For each segment, break the text into **substantive source items**: the atomic statements that carry procedural meaning — an action, a condition, a threshold or constant, a rule, an external reference, or a terminal outcome. Ignore purely stylistic prose that carries no procedural content.

Record each source item with:

- `source_item_id` — stable, e.g. `item_1`.
- `segment_id` — its origin segment.
- `text` — the exact source text.
- `disposition` — how it is handled (below).

## Step 2 — Assign a disposition

Every substantive source item gets exactly one disposition:

| Disposition | Use when | Result |
| --- | --- | --- |
| `node` | The item requires an actual acquisition, transformation, or decision at runtime | Becomes one or more executable nodes |
| `memory` | The item is a reusable policy-defined value later nodes need (threshold, code, list, definition) | Becomes a `static` predefined `memory.md` variable (selection rules in `04`) |
| `descriptive` | The item is context, background, or rationale that changes no node's behavior | Retained in its segment for traceability; no node, no variable |
| `excluded` | The item is not substantive or is out of scope | Recorded with a `disposition_reason` |

Coverage is the core control: **every substantive item must carry a disposition.** Nothing procedural may be silently dropped.

An `observe` node that captures discrete case values at least one different downstream node consumes keeps its `node` disposition and additionally emits those values as `runtime` predefined variables in `memory.md` (see selection rules in `04`); no separate `memory`-disposition item is required.

## Step 3 — Author nodes for `node`-disposition items

Author executable nodes directly and classify each into an executor category by its **primary successful result**, not by individual verbs:

- `observe` — the result is acquired facts or evidence, from a document, system, tool, or a **human-input request** (there is no separate human-input category).
- `process` — the result is transformed, calculated, populated, consolidated, or prepared information, **including a recorded valid/invalid or pass/fail finding** whose outcome does not change routing.
- `decide` — the result is the selection of one bounded policy outcome **that changes control flow** (a different successor, a terminal path, or gating downstream execution); a Decide node has at least two source-supported outcome keys, and at least two of them route differently. A pass/fail check whose outcomes all continue to the same successor is a `process` node that records the finding, not a Decide.

Rules:

- Every node cites the `source_item_ids` it is grounded in, and every `node`-disposition item is cited by at least one node.
- A single node may consolidate several closely related items; splitting one item across several nodes is rare and must stay source-faithful.
- Preserve conditions, exceptions, thresholds, calculations, scripts, system names, external references, and termination behavior. Do not add customary steps that are absent from the source.
- Full prompt and result-requirement authoring is in `03`; routing and memory are in `04`.

## Step 4 — Aggregate and resolve cross-segment references

Combine each segment's nodes into one graph. Resolve references where a step in one segment continues into another (for example "go to the review step"). Assign every node to exactly one origin segment.

## Step 5 — Completeness and hallucination review

Re-read the policy against the plan:

- **Omissions** — every substantive source item has a disposition, and every `node`/`memory` item is realized as a node or variable.
- **Hallucinations** — every node is grounded in at least one source item; remove any node with no source basis.

## Stopping conditions

Set `review_status` to `needs_review` and stop when the source requires unsupported cycles, genuine concurrency, or has ambiguous source authority or identity that cannot be resolved safely. Do not force an unsafe structure to satisfy the schema.
