# 02 — Semantic Decomposition

> Detailed decomposition rules for the authoring workflow. This resource implements §4.6 and §4.9 of the plan. Read it after segmentation (`01`); author node prompts and routing with `03` and `04`.

There is no candidate or typed-dataflow layer. You go directly from segment text to a coverage ledger of source items and a set of executor nodes.

## Step 1 — Identify source items

For each segment, break the text into **substantive source items**: the atomic statements that carry procedural meaning — an action, a condition, a threshold or constant, a rule, an external reference, or a terminal outcome. Ignore purely stylistic prose that carries no procedural content.

Atomic means independently executable or independently applicable. Split a paragraph, table row, or numbered step into separate source items when it contains multiple conditions, exceptions, actions, or outcomes that can apply separately. Preserve the exact governing clause as `text`; do not use one broad item such as "review all account documents" when the source separately governs RCSR, tax-residence, grant, and withdrawal forms.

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
| `memory` | The item is a reusable policy-defined value later nodes need (threshold, code, list, definition) | Becomes a `static` predefined `memory.json` variable (selection rules in `04`) |
| `descriptive` | The item is context, background, or rationale that changes no node's behavior | Retained in its segment for traceability; no node, no variable |
| `excluded` | The item is not substantive or is out of scope | Recorded with a `disposition_reason` |

Coverage is the core control: **every substantive item must carry a disposition.** Nothing procedural may be silently dropped.

An `observe` node that captures discrete case values two or more later nodes consume keeps its `node` disposition and additionally emits those values as `runtime` predefined variables in `memory.json` (see selection rules in `04`); no separate `memory`-disposition item is required.

## Step 3 — Perform a decision-first decomposition pass

Before consolidating any work into nodes, enumerate every source-supported:

- applicability or scope condition (`when`, `if`, `unless`, `except`, `only when`);
- document, form, evidence, role, authority, or transaction type choice;
- exception, bypass, escalation, or termination rule;
- final result, disposition, queue, owner, or destination choice.

For each candidate, ask: **does at least one outcome cause different work to execute next, select a different action, select a different destination, or terminate the path?**

- If yes, create a `decide` node for that one policy gate and route each outcome to its source-supported successor. Put branch-specific work in focused Observe or Process nodes, then OR-merge the branches at the first genuinely shared next gate.
- If no, keep the check in a Process node and record the finding in its summary. Do not create a fake Decide merely to expose valid/invalid or pass/fail.

Treat two conditions as independent when either can be evaluated or applied without the other. Give independent conditions separate Decide nodes, even when the source places them in the same paragraph. Combine conditions in one Decide only when they use the same evidence and every combined outcome has the same successor mapping; otherwise the combined node hides policy routes.

For compound conditions, write the source-supported truth table before choosing nodes:

- Keep `A AND B` in one Decide when the policy defines only two meaningful routes (both true versus every other combination) and the same evidence acquisition supports the whole test.
- Split `A AND B` into sequential Decides when `A false`, `A true/B false`, and `A true/B true` trigger different work, comments, results, or destinations.
- Keep `A OR B` in one Decide when either condition authorizes exactly the same successor and the policy does not distinguish which one matched.
- Split `A OR B` when the matching condition changes branch-specific work or provenance that downstream execution needs.

"Same evidence" means the conditions can be resolved from the same acquired facts without another document lookup, human request, tool call, or prior-node result. Shared subject matter alone does not make evidence the same.

Apply this pass recursively to downstream nodes. After splitting one broad review, inspect every remaining downstream Process prompt for another embedded applicability, type, exception, result, or destination choice. Continue until each route-changing rule is explicit.

The pass is complete only when all of the following hold:

1. Every condition candidate is mapped to a Decide or has a written reason it remains a non-routing Process finding.
2. Every Decide asks one bounded question and has at least two distinct successor paths.
3. Every branch-specific action is outside the Decide and has one focused responsibility.
4. No Observe or Process chooses whether later work runs, which final result applies, or which destination receives the case.
5. Repeating the condition scan on all newly created prompts finds no unresolved route-changing rule.

### Detailedness boundary

More detail means explicit policy routing, not one node per sentence or field:

- Split independently optional document families and scenarios.
- Split a type choice when each type invokes different validation work.
- Keep multiple field checks together when they concern one object and always execute as one review.
- Keep deficiency accumulation as Process work when clean and deficient findings both continue to the same next gate.
- Separate final-result selection from destination selection when they are governed by different rules.

### Canonical decomposition example

A broad Process named `review_transaction_kyc_and_naaf` mixed applicability, transaction-specific checks, signature handling, standalone-KYC rules, and CSP rules. The detailed graph replaced it with a forward chain:

1. `assess_common_document_review_applicability` (Decide)
2. `review_document_identity_and_profile` (Process)
3. `assess_transaction_form_applicability` (Decide) → `review_transaction_details` (Process) or skip
4. `assess_signature_handling` (Decide) → standard authentication, POA requirement, or deficiency Process
5. `review_customer_dates` and `review_risr_identity_and_title` (Process)
6. `assess_standalone_kyc_applicability` (Decide) → focused review or skip
7. `assess_csp_applicability` (Decide) → focused review or skip

This produced five real routing decisions and nine focused actions. It did **not** split every identity field, date comparison, or RISR check into pass/fail decisions because those findings all continued through the review chain.

## Step 4 — Author nodes for `node`-disposition items

Author executable nodes directly and classify each into an executor category by its **primary successful result**, not by individual verbs:

- `observe` — the result is acquired facts or evidence, from a document, system, tool, or a **human-input request** (there is no separate human-input category).
- `process` — the result is transformed, calculated, populated, consolidated, or prepared information, **including a recorded valid/invalid or pass/fail finding** whose outcome does not change routing.
- `decide` — the result is the selection of one bounded policy outcome **that changes control flow** (a different successor, a terminal path, or gating downstream execution); a Decide node has at least two source-supported outcome keys, and at least two of them route differently. A pass/fail check whose outcomes all continue to the same successor is a `process` node that records the finding, not a Decide.

Rules:

- Every node cites the `source_item_ids` it is grounded in, and every `node`-disposition item is cited by at least one node.
- A single node may consolidate several closely related items only when they share one execution responsibility and always run together. Splitting one item across a condition Decide and its branch actions is expected when one source clause contains both a gate and conditional work.
- Preserve conditions, exceptions, thresholds, calculations, scripts, system names, external references, and termination behavior. Do not add customary steps that are absent from the source.
- Full prompt and result-requirement authoring is in `03`; routing and memory are in `04`.

## Step 5 — Aggregate and resolve cross-segment references

Combine each segment's nodes into one graph. Resolve references where a step in one segment continues into another (for example "go to the review step"). Assign every node to exactly one origin segment.

## Step 6 — Completeness and hallucination review

Re-read the policy against the plan:

- **Omissions** — every substantive source item has a disposition, and every `node`/`memory` item is realized as a node or variable.
- **Hallucinations** — every node is grounded in at least one source item; remove any node with no source basis.
- **Hidden decisions** — every source-supported route-changing rule is represented by a Decide; no Process prompt chooses whether downstream work runs, which result applies, or where the case routes.
- **Over-compression** — no Process prompt combines independently optional document families, scenarios, or destinations under several unrelated `when`/`if` clauses.

## Stopping conditions

Set `review_status` to `needs_review` and stop when the source requires unsupported cycles, genuine concurrency, or has ambiguous source authority or identity that cannot be resolved safely. Do not force an unsafe structure to satisfy the schema.
