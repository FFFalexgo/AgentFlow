# Plan: Atomic Rule Extraction (schema 2.4)

## 1. Objective and scope

Extract source-grounded atomic rules from one policy Markdown file in a compact,
reviewable format: rules refer to separately registered conditions, and each rule
carries the exact source lines it came from.

This is the rule-extraction stage of the
policy-to-graph design. It produces rules,
information items, open issues and relations between items (specified in
[relationship_plan.md](relationship_plan.md)). It does not build graph nodes, routing or code.
How to run it is in the [README](README.md).

Working assumptions:

- The input is one unchanged `.md` file. Referenced documents are not fetched.
- A model interprets meaning. Code handles source indexing, schema validation,
  references, line coverage, condition merging and output files.
- Model output is a proposal. Rules still need human review before use.

## 2. What an atomic rule is

One rule expresses **one independently assessable obligation, prohibition,
permission, calculation or check**.

- Split independent actions into separate rules.
- Keep choice sets and calculations intact.
- Do not strengthen `may`/`should` into `must`. Do not leak a list introduction
  into an unrelated section.
- Definitions, examples and rationale are information, not rules, unless they
  prescribe behaviour. So are capability statements without a trigger ("You can help
  the user make a payment"), descriptions of how a tool or lookup works, and
  reminders that repeat a rule extracted elsewhere.

Rules form a **flow of checks and branches** (schema 2.4):

- Each decision is a check rule of its own ("check whether the user accepts the
  payment request"). The rules it gates carry its condition with `branch` `yes` or
  `no` and are linked from it by `conditional` relations.
- A rule's condition holds only the decision made directly before it. Earlier
  decisions on the path are carried by relations. "May lift the suspension after all
  overdue bills are paid, but not if the contract has ended" becomes a chain: check
  paid → yes: check contract ended → yes: must not lift / no: may lift. It is not
  `{"all": [A, {"not": B}]}`.
- Every check has both branches. A branch the source leaves unstated gets an inferred
  rule `R_L<condition line>_<nn>_inf`: agent / `should` / "do nothing". It is the only
  kind of rule not stated in the source.
- A procedure's trigger ("To refuel data you should:") is a check that gates only the
  first step. Later steps follow by `sequential` relations with condition `null`.
- A step that reports on an earlier action's result ("inform the user that a payment
  request has been sent") is gated on that action's success.
- Stated outcomes and facts ("the bill status will be updated to PAID") are
  information worded "When A happens, B will happen.", linked by `results_from` to
  the rule whose action is A. They take no place in the order: the steps before and
  after an outcome are related directly.
- Unknown meaning, missing references and conflicts become issues, never invented
  defaults or unconditional rules.

## 3. Output contract

A successful run writes exactly six files into a new folder:

| File | Content |
| --- | --- |
| `atomic-rules.json` | `{"schema_version": "2.4", "rules": [Rule]}` |
| `conditions.json` | `{"schema_version": "2.4", "conditions": [Condition]}` |
| `information.json` | `{"schema_version": "2.4", "information": [Information]}` |
| `issues.json` | `{"schema_version": "2.4", "issues": [Issue]}` |
| `relations.json` | `{"schema_version": "2.4", "relations": [Relation]}`, see [relationship_plan.md](relationship_plan.md) |
| `run-manifest.json` | Status, source hash/metadata, model and settings, per-call tokens, cost and time, discarded items with reasons, failures |

A failed run writes only `run-manifest.json`.

### Rule

```json
{
  "rule_id": "R_L0159_02",
  "original_line": {"157": "## Data Roaming", "159": "If a user is traveling outside ..."},
  "condition": "C_0159_02",
  "branch": "no",
  "action": {"actor": "agent", "modality": "should", "do": "enable roaming on the line at no cost to the user"}
}
```

| Field | Rule |
| --- | --- |
| `rule_id` | `R_L<first action line, 4+ digits>_<nn>`; an inferred "do nothing" rule is `R_L<condition line>_<nn>_inf` |
| `original_line` | `{"<line>": "<exact physical line text>"}` for every line the rule depends on, sorted by line. Filled in by code from the frozen source; the model only cites line numbers. Blank lines are left out. |
| `condition` | `null` = no check decides whether it applies. Otherwise a compact tree (below) holding only the decision made directly before the rule. |
| `branch` | `yes` (applies when the condition holds) or `no` (when it fails). Present exactly when `condition` is set; 2.3 files have none, which reads as `yes`. |
| `action.actor` | `agent` (whoever applies the policy), `user` or `system` |
| `action.modality` | `must`, `must_not`, `should`, `should_not`, `may` (schema 2.3 removed `will`; stated outcomes are information) |
| `action.do` | Short verb-first instruction that does not repeat the condition |

### Condition tree

```text
tree := "<condition_id>" | {"all": [tree, tree, ...]} | {"any": [tree, tree, ...]} | {"not": tree}
```

`all`/`any` need at least two children. Each group object has exactly one key.
The JSON schema enforces the structure, so no parser is needed and grouping is
never ambiguous.

### Condition

```json
{"condition_id": "C_0159_02", "subject": "line roaming enabled", "operator": "equal", "value": true}
```

| Operator | `value` |
| --- | --- |
| `equal`, `not_equal` | one string, number or boolean |
| `greater_than`, `greater_than_or_equal`, `less_than`, `less_than_or_equal` | a number, or a date/quantity as text (may name another quantity, e.g. `"plan data limit"`) |
| `one_of`, `not_one_of` | non-empty list of strings |
| `exists`, `not_exists` | `null` |

- `condition_id` is `C_<line where first stated, 4+ digits>_<nn>`.
- `subject` is a short noun phrase. Units go in the subject, e.g. `"bill amount (USD)"`.
- Negation lives only in the operator or in a `{"not": ...}` group, never in the
  subject or value. A check is registered in the positive form the source states. Its
  failed case is `branch: "no"`, not a negated twin condition.
- "After X happened" becomes a state check, e.g. `line status equal "resumed"`.

### Information and issue

```json
{"information_id": "I_L0157_01", "kind": "definition", "text": "...", "original_line": {"157": "..."}}
{"issue_id": "Q_L0130_01", "kind": "ambiguity", "description": "...", "item_ids": ["R_L0130_01"], "original_line": {"130": "..."}}
```

Information kinds: `definition` (needed to apply a rule: terms, values, limits, valid
values), `example`, `context` (background or reasons; rules apply the same without it).
A stated outcome is `definition` or `context` and may start a `results_from` relation.
Issue kinds: `ambiguity`, `missing_reference`, `conflict`, and `uncovered`.
`uncovered` issues (ID `Q_L<line>_00`) are created by code, not the model (see step 3).

## 4. What the code does

### Step 1: Freeze and index the source ([src/source.py](src/source.py))

1. Read the original bytes and record path, SHA-256, encoding, line count and any
   declared front-matter `policy_id`/`version` (left `null` when missing or
   ambiguous).
2. Split physical lines without reflowing: CRLF, CR and LF end a line; Unicode line
   separators stay inside the line.
3. Index the Markdown structure (outline, and units such as heading, paragraph,
   list, table, code and front matter) as navigation context for the model.
4. Mark structural lines (blank lines, headings, fences, table delimiters); these
   do not need to be covered by any item.

### Step 2: Extract in batches ([src/extract.py](src/extract.py), [src/protocol.py](src/protocol.py))

The source is processed in batches of `batch_size` lines (default 40). For each
batch the model receives the instructions, the **full** numbered source, the
outline and units, the focus line range, and every item accepted so far. It
returns:

```json
{"conditions": [...], "rules": [...], "information": [...], "issues": [...], "relations": [...]}
```

Model-facing items cite evidence by line number (`"lines": [159, 157]`, action
line first). Rules reference condition IDs. Code then checks each item
independently:

- schema and ID patterns, operator/value fit, condition tree shape;
- cited lines exist and are not all blank;
- IDs are new (a known item echoed back unchanged is ignored);
- a rule's condition IDs and an issue's item IDs exist; a rule has a `branch` exactly
  when it has a condition, and an inferred rule is agent / `should` / "do nothing";
- relation endpoints exist and fit the relation type, with no repeats, cycles or
  contradictions ([relationship_plan.md](relationship_plan.md) section 5).

A relation linking an item whose ID line lies after the batch is discarded the same
way; a later batch or reconcile can add it.

An item whose first line lies outside the batch is dropped and recorded in the
manifest's `discarded` list (phase `extract`). Its own batch extracts it, so
repairing it would only cost a call.

Valid items are kept unchanged. Any line in the batch that is neither structural
nor cited by a rule, information item or issue is "uncovered".

### Step 3: At most one repair per batch

If any item failed or any line is uncovered, one repair call sends only the failed
items (with their errors) and the uncovered lines. For each failed item the model
either replaces it with a corrected item of the same kind or discards it with a
reason; it may also add items to cover lines. There are no further retries, and a
bad repair reply does not fail the run:

- the reply is checked item by item; a correction or addition that is malformed,
  cites a line outside the batch, or is still invalid (including items it breaks)
  is discarded and recorded in the manifest's `discarded` list (phase `repair`), as
  is a failed item the reply does not correct;
- each line still uncovered becomes an `uncovered` issue in `issues.json` for a
  human to check, so a single label line such as `Important:` does not lose the run.

### Step 4: Reconcile once

One call reviews the whole source against all accepted items. It returns only
`upsert` (new or replaced items, same ID = replace) and `discard` (item ID plus
reason), for example for duplicates, missed qualifiers or forward references.
Code checks the result:

- an item's kind cannot change;
- relations to discarded items are dropped (a `parallel` group keeps 2+ members);
- inferred rules that no `conditional` relation leads to any more are dropped;
- conditions that no rule references are dropped;
- every reference must resolve, or the run fails;
- lines left uncovered (e.g. by a discard) become `uncovered` issues.

### Step 5: Finalize and write

1. **Merge duplicate conditions.** Conditions with the same subject (case- and
   whitespace-insensitive), operator and value are merged into the lowest ID, and
   every rule's tree and relation `via_condition` is rewritten.
2. **Fill in the source text.** Cited line numbers become `original_line` with the
   exact source text.
3. **Write the files.** Rules, information, issues and relations are sorted by
   first line, and conditions by ID. The five result files and the manifest are written; the
   manifest is also updated after every model call.

### Model calls ([src/bedrock.py](src/bedrock.py))

- **Call shape.** Each request is one Bedrock Converse call. The instructions are
  the system text, and the remaining context is JSON user content.
- **Forced tool use.** The response schema is a forced tool's input schema, and
  the tool input is the reply.
- **No hidden retries.** SDK retries are disabled, so a call is never billed twice.
- **No spending cap.** Every planned call is made. Reported cost is computed from
  actual usage only when input/output prices are given; otherwise it is `null`.
- **Incomplete replies.** A reply that is not a complete tool call (e.g.
  `max_tokens`) is recorded with its usage and fails the run.
- **Wrong-shape replies.** A reply whose top-level fields are not exactly the
  response contract's (e.g. a near-empty placeholder object) is sent once more
  with the same request; both calls are recorded, and a second bad reply fails
  the run.
- **Placeholder wrapper.** Claude sometimes nests the whole tool input under
  template placeholder keys such as `$PARAMETER_NAME` or `$FUNCTION_NAME` /
  `$PARAMETER_NAME` / `$PARAMETER_VALUE`, as an object or as JSON text. When no key
  is a response-schema field and exactly one value is an object (or JSON text of
  one), that object is used; everything else is used as sent.

Call budget for a healthy run: `ceil(lines / batch_size)` extraction calls + 1
reconciliation. For example, 682 lines at 40 per batch is 18 + 1 calls. Repairs
add at most one call per batch, and each wrong-shape reply adds one resend.

## 5. Validation

### Deterministic checks

The code enforces, as described in step 4 and step 5:

- schema validity;
- operator/value compatibility;
- condition tree shape;
- reference resolution;
- full line coverage;
- unique IDs.

Coverage is line-level: every non-structural line is cited by at least one item,
possibly an `uncovered` issue. It shows that nothing was skipped silently, not that
the interpretation is correct.

### What code cannot check

- whether a rule's meaning, modality or actor is correct;
- whether a condition's subject naming is consistent across the document (e.g.
  "line status" vs "line state");
- whether a rule cites every line it depends on.

These need human review of `atomic-rules.json` against `original_line`.

### Tests

[tests/](tests) run offline with a scripted fake model and with a fake Bedrock
client. They cover:

- healthy output files and shapes;
- call counts;
- targeted repair and discards;
- unknown references and coverage gaps;
- failures that write only the manifest;
- unusable replies, pruning and condition merging;
- operator/value rules and malformed trees;
- lossless source indexing;
- the Bedrock request shape, cost reporting and truncation handling.

### Development run (2026-11-05)

Telecom `main_policy.md` lines 1–139 (tau2), Sonnet 5, effort `high`, batch 40:
6 calls (4 extract, 1 repair, 1 reconcile), about $0.20 and 65 s per run. The
instructions were tuned on this same excerpt, so this is a development check,
not an evaluation. Observed across three runs:

- format, references and coverage were valid in every completed run;
- the count/list mismatch on line 90 was flagged each time;
- results varied between runs, and recurring errors were:
  - triggers left in `do` with a `null` condition (procedure steps, "after ...");
  - a wrong known condition reused (e.g. a bill-status condition on a line-status rule);
  - "even if X" encoded as `not X`;
  - normative lines filed as information or issues.

No extraction-quality benchmark has been run.

## 6. Known limitations

- **No line ledger and no reviewer workflow.** There is no per-character ledger
  and no acceptance command. Review is manual, and its outcome is not recorded by
  this tool.
- **No automatic migration.** Schema 1.0 results are not converted. The old
  free-form operators cannot be mapped reliably, so a fresh run is needed.
- **No automatic retries.** Malformed whole replies, transport errors and
  truncated output fail the run without retrying.
- **Full source on every call.** Every call sends the whole source; there is no
  section retrieval or token budgeting.
- **Stable IDs only within one source version.** A changed source needs a fresh
  run and an explicit old-to-new mapping outside this tool.
