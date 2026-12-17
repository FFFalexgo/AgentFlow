# Plan: Relationships Between Extracted Items (schema 2.4)

Status: implemented (2026-11-09). Development runs are in section 8. Schema 2.4
(section 10) adds check branches, inferred rules and the `context` relation.

## 1. Objective and scope

Have the model record how extracted items relate to each other, so the graph stage
(step 3 "Make Relationships" of the policy-to-graph design)
starts from source-grounded relations instead of re-reading the policy.

In scope: rule ↔ rule, information → rule and information → information relations.
Out of scope:

- **Conflicts.** Contradictions without a stated precedence stay `conflict` issues in
  `issues.json` for a human to decide; they are not relations.
- **Exceptions.** "Unless B" is already encoded in the rule's condition tree
  (`{"not": B}`), so it is not repeated as a relation.
- **Shared conditions.** Rules sharing a condition are already queryable from
  `conditions.json`.
- **Duplicates.** Reconciliation already discards them.

The model only adds meaning that is not already present in the items.

## 2. Relation types

### Rule ↔ rule

| type | Shape | Meaning |
| --- | --- | --- |
| `sequential` | `from` → `to` | `from` must happen before `to` (procedure steps, "first", "then", "before") |
| `conditional` | `from` → `to`, `via_condition`, `branch` | Whether `to` applies depends on the outcome of `from`, e.g. "check the bill is overdue" gates "send a payment request". `via_condition` names the condition in `to`'s tree that the outcome decides; `branch` (`yes`/`no`) is the outcome that leads to `to` and equals `to`'s branch. Every check has one per branch (section 10). |
| `parallel` | `members: [rule, rule, ...]` (2+) | The members apply together with no order between them |

### Information → rule and information → information

Information kinds match the relation types one to one:

| Information `kind` | Meaning | Relation it starts |
| --- | --- | --- |
| `definition` | **Required to apply** a rule: what a term means, a value, limit or date a condition uses, or which values or members are valid | `defines` |
| `example` | An example or instance of a rule or definition | `exemplifies` |
| `context` | Background, scope or reasons; rules are applied **the same way without it** | `context` (schema 2.4, section 10) |

The model classifies each item with one test: "Could some rule or condition be
applied correctly without this item?" No → `definition`; yes → `context`. When
unsure it chooses `definition`. Context that changes *when* a rule applies belongs
in the rule's condition.

Rules never point to information.

Schema 2.1 had five kinds (`definition`, `constant`, `example`, `context`,
`rationale`) and a third relation, `context`. Schema 2.4 restores the `context`
relation (section 10); the reasons below for dropping it no longer hold. Schema 2.2 merged `constant` into
`definition` and `rationale` into `context`. Because the old pairs started the same
relation, the split did not change anything downstream. It also dropped the `context`
relation:

- **No consumer.** By definition, context is not needed to apply any rule, so the
  graph stage would never act on a link to it.
- **Noisiest output.** In development run 1, all three `context` relations were weak
  or wrong (label lines, an item that was really a definition).
- **Nothing lost.** Context items stay in `information.json` with their source lines.
- **Cost.** A `definition` misclassified as `context` now loses its link silently
  rather than getting the wrong link type. The prompt therefore biases ties towards
  `definition`, and reviewers should check `context` items.

### Why these types

The information types are a reduced form of established relation sets:

- `defines` follows LegalRuleML's split between *constitutive* (defining)
  and *prescriptive* statements. It also follows DMN, where a decision needs its
  *input data* (`informationRequirement`).
- `exemplifies` follows the abstraction → instance case of RST *Elaboration*.
- The `context` kind combines RST *Background*, *Circumstance*, *Justify* and
  *Motivation*. These help a reader without changing how the target is applied, so
  they start no `defines`; schema 2.4 links them to the rules they inform with
  `context` (section 10).

Finer RST distinctions (elaboration vs definition, justification vs background) were
dropped. The model could not separate them reliably, and the graph stage would treat
them the same way. The one distinction kept is the one that matters downstream:
needed to apply a rule (`definition`) or not (`context`).

Sources:

- W. C. Mann and S. A. Thompson (1988), "Rhetorical Structure Theory: Toward a
  functional theory of text organization", *Text* 8(3).
  [Relation definitions](https://www.sfu.ca/rst/01intro/definitions.html).
- OASIS, [LegalRuleML Core Specification 1.0](https://docs.oasis-open.org/legalruleml/legalruleml-core-spec/v1.0/os/legalruleml-core-spec-v1.0-os.html).
- OMG, Decision Model and Notation (DMN), decision requirements graph; summary in the
  [Camunda documentation](https://docs.camunda.io/docs/components/modeler/dmn/decision-requirements-graph/).

## 3. Output contract

A successful run writes `relations.json` in addition to the existing four result
files. `schema_version` is `2.2` for all files and the manifest (which gains a
`relations` count), and the model protocol is `2.2`. Version 2.1 added relations;
2.2 merged the information kinds (section 2).

```json
{"schema_version": "2.1", "relations": [
  {"relation_id": "E_L0105_01", "type": "sequential", "from": "R_L0105_01", "to": "R_L0106_01",
   "original_line": {"104": "To pay an overdue bill:", "105": "...", "106": "..."}},
  {"relation_id": "E_L0105_02", "type": "conditional", "from": "R_L0105_01", "to": "R_L0107_01",
   "via_condition": "C_0105_01", "original_line": {"105": "..."}},
  {"relation_id": "E_L0009_01", "type": "parallel", "members": ["R_L0009_01", "R_L0009_02"],
   "original_line": {"9": "..."}},
  {"relation_id": "E_L0157_01", "type": "defines", "from": "I_L0157_01", "to": "R_L0159_02",
   "original_line": {"157": "..."}}
]}
```

| Field | Rule |
| --- | --- |
| `relation_id` | `E_L<first cited line, 4+ digits>_<nn>`. The model assigns it so repair and reconcile can address the relation. |
| `type` | One of the relation types in section 2 (plus `results_from` and `context`, see the README) |
| `from`, `to` | Item IDs; present on every type except `parallel` |
| `members` | Rule IDs, 2 or more, distinct; only on `parallel` |
| `via_condition` | Only on `conditional`, where 2.4 requires it. Omitted from the file when absent. |
| `branch` | `yes` or `no`; only on `conditional`, where 2.4 requires it. Equals the target rule's `branch`. |
| `original_line` | Exact text of the cited evidence lines. As with rules, the model cites line numbers and code fills in the text. |

The model-facing form has `lines` instead of `original_line`.

## 4. When it runs

Relations are produced in the **same model calls** as extraction; there are no
extra calls. Every extract, repair and reconcile reply gains a fifth list,
`relations`, next to `conditions`, `rules`, `information` and `issues`.

| Phase | Relations |
| --- | --- |
| extract (per batch) | Relations whose first cited line lies in the batch. They may point back to any earlier item. One that links an item whose ID line (`R_L<line>`, `I_L<line>`) lies after the batch is discarded and logged without a repair; a later batch or reconcile can add it. |
| repair | Invalid relations are returned with their errors, like invalid rules. The model replaces or discards each one. A repaired relation that links a later item is discarded the same way. |
| reconcile | Sees the whole document. It upserts relations (same ID = replace) and discards relations, which covers cross-batch links. Relations to items it discards are then dropped and logged (phase `reconcile`). A `parallel` group loses the discarded member and is dropped only if fewer than 2 remain. |
| finalize | Merging duplicate conditions also rewrites `via_condition`. |

Relations do not count towards line coverage; only rules, information and issues do.

## 5. Deterministic checks

Failures inside a batch go to the existing single repair call. Failures after
reconcile fail the run.

- IDs are unique and match the pattern. Cited lines exist and are not all blank.
  The first cited line lies within the batch.
- Endpoints exist and fit the type:
  - `sequential`, `conditional` and `parallel` link rules only.
  - `defines` starts at a `definition` and `exemplifies` at an `example` information
    item; each ends at a rule or information item. A `context` item starts nothing.
- No self-relations and no repeated `(type, from, to)`.
- `via_condition`, when given, appears in the condition tree of `to`, and a
  `conditional` relation's `branch` equals `to`'s `branch`.
- An inferred rule (`_inf`) is reached only by `conditional` relations and starts none.
  After reconcile, an inferred rule that no `conditional` reaches is dropped and logged.
- `context`, like `results_from`, starts at `definition` or `context` information and
  ends at a rule.
- No cycles in `sequential` + `conditional` combined, and none in information →
  information relations.
- No contradictions:
  - two members of a `parallel` group must not be ordered by
    `sequential`/`conditional`;
  - the same pair must not be both `sequential` and `conditional`.
- A rule with no relations is valid.

Shape checks (self-links, distinct members, `via_condition` only on `conditional`,
endpoint ID patterns) are part of the model-facing schema. Checks between relations
(repeats, contradictions, cycles) are charged to the item that appears later. In a
batch, that is the new item, so an accepted item is never sent back to repair. Every
relation on a cycle is charged.

## 6. Code changes (done)

| File | Change |
| --- | --- |
| [src/models.py](src/models.py) | `RelationId`, `RelationType`, `OrderedRelation` (sequential/conditional), `ParallelGroup`, `InformationRelation` (defines/exemplifies); `InformationKind` reduced to definition/example/context; `Result.relations`; `SCHEMA_VERSION = "2.2"` |
| [src/protocol.py](src/protocol.py) | Proposed relation shapes with `lines`. Add `relations` to `Batch`, so `Repair` and `Patch` carry it. Add a RELATIONS section to `INSTRUCTIONS` covering the type definitions, the "applied without it?" test, not repeating conditions, and conflicts as issues. |
| [src/extract.py](src/extract.py) | `relations` in `CONTRACTS`/`ID_FIELDS`. Endpoint and kind checks in `_reference_errors`. A new check for cycles and contradictions. Drop dangling relations in `_reconcile`. Rewrite `via_condition` in `result()`. Write `relations.json`. Add a `relations` count to the manifest. |
| [tests/](tests) | Healthy run with all shapes; wrong endpoint type or source kind; cycle → repair → failure; contradictory `parallel`/`sequential`; dangling relation dropped after a reconcile discard; `via_condition` rewritten by a condition merge |
| [README.md](README.md), [plan.md](plan.md) | Output folder table, relation contract, call behaviour |

## 7. Risks and limitations

- **Larger replies.** Each reply grows, so long batches are more likely to hit
  `max_tokens`. Mitigation: lower `--batch-size`.
- **Cross-batch relations depend on reconcile.** A relation the batch could not
  see is only added if reconcile finds it.
- **Judgement-heavy types.** `conditional` and the `definition` vs `context` kind depend on
  model judgement. Code checks structure and kinds, not meaning; relations still
  need human review.
- **Prompt change may shift rule quality.** The instructions were tuned on the
  telecom excerpt (lines 1–139). Re-run that excerpt and compare against the
  earlier development runs before relying on the change (section 8).
- **Older results.** Folders written by schema 2.0 (e.g. `result/telecom_main_L1-139`)
  have no `relations.json`. Folders written by 2.1 (both development runs in section 8)
  use the old kinds and the `context` relation. Neither is migrated.
- **Silent loss on misclassification.** A needed item classified as `context` gets no
  relation and no error. For example, run 2 filed "current time is 2025-02-25" as
  context, although "contract end date less_than current date" depends on it.

## 8. Development runs (2026-11-09)

Telecom `main_policy.md` lines 1–139 (tau2), Sonnet 5, effort `high`, batch 40. The
relation instructions were tuned on this same excerpt, and its own cases are used as
examples in the prompt. These are development checks, not an evaluation.

| Run | Calls | Cost, time | Rules / relations | Observed |
| --- | --- | --- | --- | --- |
| 1 (`result/telecom_main_L1-139_relations`) | 7 | $0.28, 76 s | 36 / 20 | Procedure chains and the overdue-check `conditional` correct. Wrong: the may-lift / must-not-lift exception pair related as `conditional`; the plan data limit linked as `context` (its item was kind `context`); label lines linked as `context`; a definition linked to a rule restating it. |
| 2 (`result/telecom_main_L1-139_relations_v2`), after the prompt fix | 6 | $0.23, 59 s | 29 / 16 | None of the four run-1 errors recurred. The data limit is now a `definition` linked by `defines`. Label lines still became information items, but no relation used them. |

Prompt changes between the runs:

- `conditional` requires that `from` produces a result settling a named condition of `to`.
- Rules whose conditions exclude each other (alternatives, exceptions) are never related.
- Information `kind` uses the same "needed to apply?" test as `defines` vs `context`.
- Labels are not information items.

Open after run 2:

- The step-117 "check overdue before sending" rule is still not linked to the send rule.
- The two-step transfer on line 13 became one rule in run 2, so it has no `sequential` link.
- A relation to a later item discarded in batch 1 was not re-added; reconcile adds little.
- No `parallel` group appeared in either run.
- Rule counts vary between runs (30, 36, 29). A single run cannot separate prompt effects
  from run-to-run variance. The fix must be validated on a policy it was not tuned on.

Both runs used schema 2.1. Schema 2.2 (section 2) merged the information kinds and
dropped the `context` relation afterwards; it has not been run against Bedrock yet.

## 9. Prompt changes from the salary-income review (2026-11-20)

A manual review of `result/salary_income_prepared_for_extraction` (schema 2.3) against
`policy/salary_income_prepared_for_extraction.md` found 7 wrong or misleading relations
among 15, about 30 missing rule-to-rule relations, and no information relations at
all. The result folder was corrected by hand. The relation-building instructions in
[src/protocol.py](src/protocol.py) now state each fix as a general rule:

| Observed in the run | Instruction added |
| --- | --- |
| A check linked to its own exemption ("validate the name" → "not required if page 1 is missing"), and the check still applied in an exempted case | The check's condition excludes every listed exemption; alternatives and exceptions stay unrelated (already a "Never relate" case). |
| A rule gated on the failure of its own check | A rule's condition never contains the failure of its own check. |
| One document's condition ("name on paystub ≠ application") reused for T4, NOA, PITR and POI; a T4 condition reused for PITR | Reuse a condition only when its subject fits; a check repeated across documents gets a subject that fits all of them. |
| "Verify X; if not, refer to Y" pairs extracted as two rules with no relation | Check-then-follow-up: the check carries the selecting condition (e.g. document type), the follow-up carries only the failure condition, and they are related `conditional` via that condition. |
| A note comparing a different quantity ("vs annualized pay") linked from a step comparing "vs declared income" | `from` must check the same quantity `via_condition` compares; otherwise a separate comparison rule is emitted for the note and related instead. |
| A note adding a further check linked `sequential` | Not sequential unless the source orders the two. |
| 17 `definition` items with no `defines` relation | Every definition needs at least one `defines`; typical targets listed (option tables, footnotes, expected-value lists, accepted substitutes). |
| Option 1 and Option 2 repeat the same steps but got different relations and conditions | Reconcile checks that every definition has a `defines` relation (including to later items) and that repeated sections match. |

These changes have not been run against Bedrock yet. As in section 8, re-run both the
telecom excerpt and the salary-income policy and compare before relying on them.

## 10. Check branches and context relations from the telecom review (2026-11-26)

A hand-corrected version of development run 1 (`telecom_main_L1-139_relations`,
31 rules, 87 relations) is the reference for what the extraction should produce. It
differs from the 2.3 instructions in two structural ways, which schema 2.4 adopts.
The corrected result validates against the 2.4 contracts after mapping its 2.1
`constant` kind to `definition`.

**Decisions are explicit flows.** Each gated action has its own check rule. The
check links to the rule on each outcome with a `conditional` relation carrying
`branch`. When the source states no action for an outcome, an inferred
`R_..._inf` "do nothing" rule ends that path. A rule's condition holds only the
decision directly before it, and the relations carry the rest of the path. A graph
can therefore read each decision node and its labelled exits straight from
`relations.json`.

**Background is linked.** About 60 `context` relations connect background items to
the rules they inform. Section 2 had dropped the relation because nothing consumed
it. The reference result shows the opposite: an agent applying "send the payment
request" needs "a user can only have one bill in AWAITING PAYMENT" and "the tool does
not check if the bill is overdue" at hand.

| Observed in the reference result | Instruction or contract change |
| --- | --- |
| "If the user accepts the payment request, make the payment" → check rule + action (`yes`) + "do nothing" (`no`) | DECISIONS: every decision is a check rule; every check has both branches; inferred `_inf` rules, agent / `should` / "do nothing" only |
| "May lift after all overdue bills are paid; must not if the contract end date is past, even if paid" → check paid → check contract ended → must not lift (`yes`) / may lift (`no`) | Compound triggers and exceptions are chains of checks, not `{"all": [A, {"not": B}]}`; a rule's condition is only the directly preceding decision |
| "To refuel data you should:" → a check gating only the first step; later steps have condition `null` and follow by `sequential` | A procedure's trigger is a check; steps no longer inherit it |
| "Inform the user that a payment request has been sent" gated on "payment request sent" = true from "send the payment request" | A step reporting an earlier action's result is gated on that action's success |
| "Check the bill status is overdue" → `sequential` → "check the amount due" → `conditional` (via the overdue condition) → "send the payment request" | Consecutive checks are sequential; the branches start at the last check before the dependent step |
| "You can help the user make a payment", "You can look up customer information using ...", "the send payment request tool will not check ...", the line-117 reminder → `context` information | Capability statements, tool behaviour and reminders that repeat a rule are context information, not rules |
| Those items linked to every step of their procedure | New `context` relation (context or definition information → rule), never to inferred rules |
| Entity attribute lists ("Each line has ...") kept as `definition` with no `defines` | A data-model description stays a definition even when no rule uses it yet; `defines` is required only where a rule's check or condition compares against it |
| Outcomes ("the bill status will be updated to PAID") linked to the causing rule | Unchanged: still `results_from`, which matches the reference's targets one to one |

Not adopted from the reference: the 2.1 `constant` kind (merged into `definition` in
2.2), `before ...` clauses inside `action.do` (order is a `sequential` relation), and
the label line "To refuel data you should:" as an information item (it now gives the
trigger check). The overdue-payment procedure in the reference has no trigger check,
although the new instructions would emit one.

Compatibility: every field 2.4 adds is optional in the output contracts. 2.3 results
such as `result/salary_income_prepared_for_extraction` still load in `build-db`, and
a missing `branch` reads as `yes`. Model replies must give `branch` on every rule with
a condition, and `via_condition` and `branch` on every `conditional` relation.

These instructions have not been run against Bedrock yet. Re-run the telecom excerpt
and compare it with the reference result. Then re-run the salary-income policy, whose
exemption and check-then-follow-up rules (section 9) are now expressed as branches.
