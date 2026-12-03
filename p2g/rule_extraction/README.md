# Atomic rule extraction

Turns one Markdown policy into atomic rules, with conditions registered once and
referenced by ID, and the relations between extracted items. It produces rules, not
graph nodes. The design and the exact behaviour of the code are in [plan.md](plan.md);
relations are specified in [relationship_plan.md](relationship_plan.md).

## Run it on a Markdown policy

Run from `service/`. `PYTHONPATH=agentflow-agentcore-runtime:..` makes the shared AWS
settings (`service/config/aws.toml`, credentials in `service/.env`) and the repo-root
`p2g` package importable.

1. **Run:**

   ```bash
   PYTHONPATH=agentflow-agentcore-runtime:.. .venv/bin/python -m p2g.rule_extraction run \
     ../policy/salary_income_prepared_for_extraction.md \
     ../p2g/rule_extraction/result/salary_income_prepared_for_extraction_new
   ```

   Replace the policy path and the output folder (it must not exist yet).
   Before any model call it prints the plan, for example
   `109 lines -> 3 extraction calls + 1 reconciliation (+ up to 3 repairs)`.
   There is no spending cap: every planned call is made.
2. **Read the result** in the output folder (below). Exit code `0` means
   completed; `1` means failed, and `run-manifest.json` says where and why.

Options:

| Option | Default | Meaning |
| --- | --- | --- |
| `--model` | `global.anthropic.claude-sonnet-5` | Bedrock model ID |
| `--input-usd-per-mtok`, `--output-usd-per-mtok` | not set | Current Bedrock prices; when both are given the manifest reports cost, otherwise `cost_usd` is `null` |
| `--batch-size` | `40` | Source lines per extraction call |
| `--max-tokens` | `32000` | Max output tokens per call; a truncated reply fails the run |
| `--reasoning-effort` | not sent | `low`/`medium`/`high`, sent as `output_config.effort` (Claude) |

The policy is sent to the selected Bedrock model. Use only models and data that are
approved for that policy.

## Output folder

| File | Content |
| --- | --- |
| `atomic-rules.json` | `{"schema_version": "2.4", "rules": [...]}` |
| `conditions.json` | `{"schema_version": "2.4", "conditions": [...]}` |
| `information.json` | Information that prescribes nothing, by `kind`: `definition` (needed to apply a rule), `example`, or `context` (background). Stated outcomes are worded "When A happens, B will happen." |
| `issues.json` | Ambiguities, missing references, conflicts, and `uncovered` lines no item cites, for a human to decide |
| `relations.json` | `{"schema_version": "2.4", "relations": [...]}`: links between rules and information items |
| `run-manifest.json` | Source hash, model, settings, per-call tokens/cost/time, discards, status, failures |

A failed run contains only `run-manifest.json`.

Rules form a flow of checks and branches. "If the user accepts the payment request,
use the make_payment tool" becomes a check, the action on its `yes` branch, and an
inferred "do nothing" rule on its `no` branch, because the source states nothing for it:

```json
{"rule_id": "R_L0111_02", "original_line": {"111": "..."}, "condition": null,
 "action": {"actor": "agent", "modality": "must", "do": "check whether the user accepts the payment request"}}
{"rule_id": "R_L0111_01", "original_line": {"111": "..."}, "condition": "C_0111_01", "branch": "yes",
 "action": {"actor": "agent", "modality": "must", "do": "use the make_payment tool to make the payment"}}
{"rule_id": "R_L0111_03_inf", "original_line": {"111": "..."}, "condition": "C_0111_01", "branch": "no",
 "action": {"actor": "agent", "modality": "should", "do": "do nothing"}}
```

Condition:

```json
{"condition_id": "C_0159_02", "subject": "line roaming enabled", "operator": "equal", "value": false}
```

- `original_line`: the exact text of every source line the rule depends on.
- `condition`: `null` (no check decides whether it applies), a condition ID, or
  `{"all": [...]}`, `{"any": [...]}`, `{"not": ...}`. It holds only the decision made
  directly before the rule; earlier decisions on the path are carried by relations.
- `branch`: `yes` (applies when the condition holds) or `no` (when it fails). Present
  exactly when `condition` is set.
- `R_L<line>_<nn>_inf`: an inferred rule, the only kind not stated in the source. It is
  always agent / `should` / "do nothing" on a branch the source leaves unstated, and
  only a `conditional` relation leads to it.
- `action.actor`: `agent` (whoever applies the policy), `user` or `system`.
- `action.modality`: `must`, `must_not`, `should`, `should_not` or `may`. A stated
  outcome or fact ("the bill status will be updated to PAID") is information, not a rule.
- `operator`: `equal`, `not_equal`, `greater_than`, `greater_than_or_equal`,
  `less_than`, `less_than_or_equal`, `one_of`, `not_one_of`, `exists`, `not_exists`.

Relations (produced in the same model calls; no extra calls):

```json
{"relation_id": "E_L0105_01", "type": "sequential", "from": "R_L0105_01", "to": "R_L0106_01", "original_line": {"105": "..."}}
{"relation_id": "E_L0009_01", "type": "parallel", "members": ["R_L0009_01", "R_L0009_02"], "original_line": {"9": "..."}}
{"relation_id": "E_L0111_02", "type": "conditional", "from": "R_L0111_02", "to": "R_L0111_01", "via_condition": "C_0111_01", "branch": "yes", "original_line": {"111": "..."}}
{"relation_id": "E_L0157_01", "type": "defines", "from": "I_L0157_01", "to": "R_L0159_02", "original_line": {"157": "..."}}
{"relation_id": "E_L0112_01", "type": "results_from", "from": "I_L0112_01", "to": "R_L0111_01", "original_line": {"112": "..."}}
{"relation_id": "E_L0116_01", "type": "context", "from": "I_L0116_01", "to": "R_L0105_01", "original_line": {"105": "...", "116": "..."}}
```

| `type` | Links | Meaning |
| --- | --- | --- |
| `sequential` | rule → rule | `from` must happen before `to` |
| `conditional` | rule → rule, with `via_condition` and `branch` | the outcome of `from` decides whether `to` applies; `branch` is `to`'s branch. Every check has one per branch. |
| `parallel` | `members`: 2+ rules | apply together, in no order |
| `defines` | definition information → rule or information | needed to apply the target |
| `exemplifies` | example information → rule or information | an example of the target |
| `results_from` | definition or context information → rule | the stated outcome is caused by the rule's action |
| `context` | definition or context information → rule | background the agent keeps in mind while applying the rule, e.g. "a user can only have one bill in AWAITING PAYMENT at a time" → every step of the payment procedure |

`context` information (background or reasons) starts only `results_from` and `context`. An outcome
takes no place in the order: the steps before and after it are linked directly, e.g.
"make the payment" → "check the status is PAID", with "the status will be updated to
PAID" attached to the first step by `results_from`.

## Load a result into LadybugDB

`build-db` validates a completed result directory and builds a new
[LadybugDB](https://docs.ladybugdb.com/) graph file from it. The JSON files stay the
source of truth; rebuild the database whenever they change. It needs the optional
`graphdb` extra (`poetry install --extras graphdb` in `service/`, which installs `ladybug`).

```bash
PYTHONPATH=.. .venv/bin/python -m p2g.rule_extraction build-db \
  ../p2g/rule_extraction/result/<run> ../p2g/rule_extraction/result/<run>.lbdb
```

Validation runs before anything is written, and every problem is reported:

- all five extraction files and `run-manifest.json` exist and share one `schema_version`,
  2.4 or 2.3, match the [models](src/models.py), and the run status is `completed`.
  2.3 results have no `branch`, which reads as `yes`. Older results are rejected, so
  rerun the extraction;
- every referenced condition, rule, information and issue ID exists, each information
  relation starts at the right information kind, `results_from` and `context` end at a
  rule, `via_condition` is in the target rule's condition, a `conditional` relation's
  `branch` matches its target's, and only a `conditional` relation touches an inferred rule;
- `ontology.json`, when present, passes
  [validate_ontology.py](ontology/information-to-ontology/scripts/validate_ontology.py)
  and its `source.information_schema_version` matches the result's schema version.

After loading, node and edge counts are checked against the input. An existing database
path is never overwritten.

| Node | From |
| --- | --- |
| `Rule`, `Condition`, `Information`, `Issue` | extraction files; `source_lines` and `source_text` keep the cited policy lines; `Rule.branch` is the rule's branch |
| `ParallelGroup` | each `parallel` relation |
| `Concept`, `Property`, `Enumeration`, `EnumValue`, `Constraint`, `Reason`, `Fact`, `CompetencyQuestion` | `ontology.json` |
| `Run` | run ID, policy path and hash, model, code version |

| Edge | Meaning |
| --- | --- |
| `USES_CONDITION` | rule → every condition in its condition tree (the tree is in `Rule.condition_json`) |
| `PRECEDES` | `sequential` or `conditional` relation, rule → rule (`type`, `via_condition`, `branch`) |
| `IN_GROUP` | rule → parallel group |
| `INFORMS` | `defines`, `exemplifies`, `results_from` or `context`, information → rule or information |
| `CONCERNS` | issue → the items it lists |
| `SUBCLASS_OF`, `HAS_PROPERTY`, `HAS_RANGE`, `INVERSE_OF`, `HAS_VALUE` | ontology structure |
| `ABOUT`, `HAS_REASON`, `REASON_USES`, `REASON_CONDITION` | constraints and their reasons |
| `REFERS_TO` | `rule_references`: rule → ontology term |
| `EVIDENCED_BY` | ontology element → information item (`source_lines`) |

Unmapped information items keep their reason in `Information.unmapped_reason`.

Example queries (Python: `ladybug.Connection(ladybug.Database(path, read_only=True)).execute(query, params)`):

```cypher
// Rules about a concept or any of its subclasses
MATCH (r:Rule)-[:REFERS_TO]->(:Concept)-[:SUBCLASS_OF*0..10]->(:Concept {concept_id: $concept})
RETURN DISTINCT r.rule_id, r.modality, r.action, r.source_lines;

// One rule with its conditions, defining information and the rules that follow it
MATCH (r:Rule {rule_id: $rule})
OPTIONAL MATCH (r)-[:USES_CONDITION]->(c:Condition)
OPTIONAL MATCH (i:Information)-[:INFORMS]->(r)
OPTIONAL MATCH (r)-[:PRECEDES]->(next:Rule)
RETURN c.subject, c.operator, c.value_json, i.text, next.rule_id;

// Source evidence for an ontology property
MATCH (p:Property {property_id: $property})-[e:EVIDENCED_BY]->(i:Information)
RETURN i.information_id, e.source_lines, i.source_text;
```

## Folder layout

```text
p2g/rule_extraction/
  __main__.py      entry point for `python -m p2g.rule_extraction`
  src/             all source code
  tests/           offline tests
  result/          run output folders
  README.md, plan.md, relationship_plan.md
```

| File | Responsibility |
| --- | --- |
| [src/source.py](src/source.py) | Read the policy bytes, split physical lines, index Markdown structure |
| [src/models.py](src/models.py) | Output contracts: rule, condition, condition tree, information, issue, manifest |
| [src/protocol.py](src/protocol.py) | What the model receives and must return, and its instructions |
| [src/extract.py](src/extract.py) | Batches, repair, reconciliation, checks, condition merging, writing files |
| [src/bedrock.py](src/bedrock.py) | Bedrock Converse call with forced tool use and no retries |
| [src/cli.py](src/cli.py) | The `run` and `build-db` commands |
| [src/graph_db.py](src/graph_db.py) | Validate a result directory and load it into LadybugDB |

## Tests

```bash
PYTHONPATH=agentflow-agentcore-runtime:.. .venv/bin/python -m pytest ../p2g/rule_extraction/tests -q
```

The tests are offline: a scripted fake model replaces Bedrock. They check the
mechanics, not extraction quality. Results still need human review.
