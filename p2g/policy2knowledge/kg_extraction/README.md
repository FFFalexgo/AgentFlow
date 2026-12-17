# Atomic rule extraction

Turns one Markdown policy into atomic rules, with conditions registered once and
referenced by ID, and the relations between extracted items. It produces rules, not
graph nodes. The design and the exact behaviour of the code are in [plan.md](plan.md);
relations are specified in [relationship_plan.md](relationship_plan.md).

## Run it on a Markdown policy

Run from `service/`. `PYTHONPATH=agentflow-agentcore-runtime:..` makes the shared AWS
settings (`service/agentflow-agentcore-runtime/config/aws.toml`; credentials from the
standard boto3 chain, such as an `AWS_PROFILE` SSO profile, or an optional `service/.env`) and the repo-root
`p2g` package importable.

1. **Run:**

   ```bash
   PYTHONPATH=agentflow-agentcore-runtime:.. .venv/bin/python -m p2g.policy2knowledge extract \
     ../policy/salary_income_prepared_for_extraction.md \
     ../p2g/rule_extraction/result/salary_income_prepared_for_extraction_new
   ```

   Replace the policy path and the output folder (it must not exist yet). The legacy
   `python -m p2g.rule_extraction run ...` and `python -m p2g.policy2knowledge.kg_extraction extract ...`
   still work. Earlier runs stay in `p2g/rule_extraction/result/` (historical location, deliberately not moved).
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
| `atomic-rules.json` | `{"schema_version": "2.5", "rules": [...]}`; a rule may add `event` and `scope_id` |
| `conditions.json` | `{"schema_version": "2.5", "conditions": [...]}`; a condition may add typed bindings |
| `information.json` | Information that prescribes nothing, by `kind`: `definition` (needed to apply a rule), `example`, or `context` (background). Stated outcomes are worded "When A happens, B will happen." |
| `issues.json` | Ambiguities, missing references, conflicts, and `uncovered` lines no item cites, for a human to decide |
| `relations.json` | `{"schema_version": "2.5", "relations": [...]}`: links between rules and information items |
| `entities.json` | Document-local entity registry (see [Shared semantic IR](#shared-semantic-ir-schema-25)) |
| `bundles.json` | `scopes` and semantic `bundles`: alternatives, exceptions, applicability, requirements |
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

## Shared semantic IR (schema 2.5)

Schema 2.5 keeps everything above and adds records that say what the policy talks about, so a
knowledge graph or a later ontology induction does not need another pass over the policy.
All of them are optional in a reply and in the files; 2.3 and 2.4 results load unchanged and are
never back-filled. Records are document-local: nothing here merges entities across documents or
claims a class hierarchy. The JSON files are the only source of truth; claims, bundles and
relations are projected into the graph, never stored twice.

| Record | Lives in | Purpose |
| --- | --- | --- |
| Entity `ENT_L<line>_<nn>` | `entities.json` | `kind`: `instance`, `variable` (each/any of a type, needs `ranges_over` or a scope that declares it), `type_reference`, or `role` (a part played, e.g. Primary Document). `type_hint`, stated `aliases`, `evidence`. A document type and the role it plays are different entities. |
| Event | `rule.event` | `predicate`, `source_text`, `negated`, `temporal`, `participants[{role, target, qualifiers, evidence}]`. Core roles: agent, object, source, target, input, output, instrument, purpose, beneficiary, document_role; a domain role is `x_<name>`. Actor, modality and `do` stay on the rule. Never on an inferred rule. |
| Typed condition | `conditions.json` | `subject_ref`, `typed_value` (quantity with unit, number, string, boolean, date, enumeration), `value_ref` (compare with another entity or attribute), `quantifier`, `period`, `evidence`, `scope_ids`. `subject/operator/value` keep the source wording. Conditions merge only when wording **and** bindings match; merged ones keep every occurrence's evidence and scope. |
| Claim `CL_L<line>_<nn>` | `information.claims` | subject, predicate (open vocabulary; `source_predicate` keeps the source words), object, `condition` (reuses condition IDs), `condition_status` (`unconditional` / `conditional` / `unresolved`), `period`, `scope_id`, `evidence` |
| Calculation `CA_L<line>_<nn>` | `information.calculations` | `output`, `inputs`, `expression` tree (data, never executed), `outcome` (`computed` / `blank` / `invalid`), `unit`, `rounding`, `period`, `condition`. One record per case, so a stated exception is its own record. |
| Scope `S_L<line>_<nn>` | `bundles.json` | document, section, product, jurisdiction, effective_period, entity, alternative or event scope, with `parent_id`; records point to it instead of repeating it |
| Bundle `B_L<line>_<nn>` | `bundles.json` | `kind` requirements / alternatives / exception / applicability; `operator` all, any, exactly_one, at_least, at_most, not; `members`, and `targets` for exception and applicability |
| Evidence | everywhere | `line` and `mention` come from the model; code resolves `span`, `unit_id`, `heading`, table `row` / `column` and the `<br>` or list `item` from the source index. A mention not found exactly once keeps the line and sets `unresolved`. |

An OR inside a condition stays an `{"any": ...}` tree, an OR between permitted actions or documents is an
`alternatives` bundle, and actions that run together stay a `parallel` relation. A bundle never makes an
alternative's requirement unconditional and never implies the alternatives exclude each other.
`validation.graph.governing_context(result, rule_id)` returns a rule's scope chain, the conditional
gates on the paths to it and the bundles that compose it, without copying them onto the rule.

Validation (`validation.semantic.check`, used while extracting and when loading) covers unique IDs, entity,
claim, condition, scope and bundle references, participant roles, bound variables, quantifier targets,
evidence locations and evidence inside the item's own lines, alternative membership, exception targets,
inferred rules in bundles, and scope or bundle cycles. It cannot tell whether a record preserves the
policy's meaning: that still needs human review. Issues may cite claim, calculation, bundle, entity and scope
IDs in `item_ids`. A claim with `condition_status: "unresolved"` is allowed while extraction and reconciliation
run, but the final result must have a non-`uncovered` issue that lists the claim's ID; without one the run fails
(and `build-db` rejects the directory). With one, the claim stays in the output and validation emits a warning.
An unresolved evidence span (`evidence.unresolved`) is only a location problem and never makes a claim unresolved.

In LadybugDB the same records become `Entity`, `Event`, `Claim`, `Calculation`, `SemanticBundle`, `Scope`,
`Literal` and `Evidence` nodes connected by `HAS_EVENT`, `HAS_PARTICIPANT {role, attribute, qualifiers}`,
`HAS_SUBJECT`, `HAS_OBJECT`, `HAS_INPUT`, `HAS_OUTPUT`, `HAS_CLAIM`, `HAS_CALCULATION`, `HAS_CONDITION`,
`CONDITION_REFERS {side, attribute}`, `HAS_ALTERNATIVE`, `HAS_EXCEPTION`, `HAS_MEMBER`, `APPLIES_TO`, `IN_SCOPE`,
`RANGES_OVER`, `SCOPES_ENTITY`, `DECLARES` and `EVIDENCED_BY`. Open-vocabulary predicates and roles are
property values, never table or edge names.

## Load a result into LadybugDB

`build-db` validates a completed result directory and builds a new
[LadybugDB](https://docs.ladybugdb.com/) graph file from it. The JSON files stay the
source of truth; rebuild the database whenever they change. It needs the optional
`graphdb` extra (`poetry install --extras graphdb` in `service/`, which installs `ladybug`).

```bash
PYTHONPATH=.. .venv/bin/python -m p2g.policy2knowledge build-db \
  ../p2g/rule_extraction/result/<run> ../p2g/rule_extraction/result/<run>.lbdb
```

Validation runs before anything is written, and every problem is reported:

- all five extraction files and `run-manifest.json` exist and share one `schema_version`,
  2.5, 2.4 or 2.3, match the [schemas](../schemas), and the run status is `completed`.
  2.5 also needs `entities.json` and `bundles.json`. 2.3 results have no `branch`, which
  reads as `yes`. Older results are rejected, so rerun the extraction;
- every semantic reference, shape and evidence location passes `validation.semantic` (see above);
- every referenced condition, rule, information and issue ID exists, each information
  relation starts at the right information kind, `results_from` and `context` end at a
  rule, `via_condition` is in the target rule's condition, a `conditional` relation's
  `branch` matches its target's, and only a `conditional` relation touches an inferred rule;
- `ontology.json`, when present, passes
  [validate_ontology.py](legacy/information-to-ontology/scripts/validate_ontology.py)
  and its `source.information_schema_version` matches the result's schema version.

`graph_db.load_extraction` runs the same checks without ever reading `ontology.json`; the ontology
induction package ([ontology/](../ontology/README.md)) uses it so a neighboring ontology cannot leak into induction.
The `legacy/information-to-ontology` skill and its validator are the old information-to-`ontology.json` workflow;
they are separate from the new ontology induction code in `p2g/policy2knowledge/ontology/`.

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
| `EVIDENCED_BY` | ontology element → information item or rule (`source_lines`) |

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
p2g/policy2knowledge/
  __main__.py cli.py   `python -m p2g.policy2knowledge extract|build-db|profile|validate|export-schemas`
  schema_export.py     export (or --check) the generated JSON Schemas; storage.py shared atomic JSON writes
  compat.py            explicit aliases for the legacy import paths
  schemas/             data contracts only (Pydantic); the single source of truth
    common/            base.py source.py (versions, primitives, source index)
    kg_extraction/     entity.py condition.py rule.py information.py relation.py bundle.py issue.py
                       result.py (Result and one envelope model per persisted file), manifest.py
                       protocol.py (model-facing contracts: Batch, Repair, Patch, Request, Reply, Proposed*)
    ontology/          build.py candidates.py common.py (profiles and build manifest)
    graph/graph.py     LadybugDB node and relationship tables
    generated/         exported JSON Schemas (committed): kg_extraction/ (+ protocol/) and ontology/
  kg_extraction/       this package
    prompts/           instruction text per phase (extraction, repair, reconciliation)
    extraction/        pipeline, parsing, repair, reconciliation, assembly
    validation/        references (cross-record), semantic, graph (cycles, traversal)
    source.py evidence.py persistence.py graph_db.py bedrock.py cli.py
    models.py protocol.py extract.py   compatibility re-exports
    legacy/information-to-ontology/    the old ontology.json skill and validator
    README.md, plan.md, relationship_plan.md, SCHEMA_SUMMARY.md
  ontology/            ontology induction (see its README)
  tests/               offline tests: kg_extraction/, ontology/, integration/
p2g/rule_extraction/   legacy import shim + result/ (historical run output, not moved)
p2g/ontology/          legacy import shim
```

| File | Responsibility |
| --- | --- |
| [../schemas/](../schemas) | Persisted contracts (rule, condition, information, relation, bundle, issue, entity, manifest), model-facing protocol contracts and the graph schema. Depends only on Pydantic and itself |
| [prompts/](prompts) | Instruction text for the extract, repair and reconcile phases; `instructions_for(phase)` assembles one. Response schemas come from the Pydantic models, never from prompt text |
| [source.py](source.py) | Read the policy bytes, split physical lines, index Markdown structure |
| [evidence.py](evidence.py) | Resolve evidence spans, table cells and headings from the source index |
| [extraction/pipeline.py](extraction/pipeline.py) | The lifecycle: batches, one repair per batch, one reconciliation, `run`, `code_version` |
| [extraction/parsing.py](extraction/parsing.py) | Parse an extract reply item by item into accepted items and repair problems |
| [extraction/repair.py](extraction/repair.py) | Apply the single repair reply |
| [extraction/reconciliation.py](extraction/reconciliation.py) | Apply the reconciliation patch |
| [extraction/assembly.py](extraction/assembly.py) | Condition merging, original text, evidence resolution, the final `Result` |
| [validation/references.py](validation/references.py) | Cross-record checks for proposed items and for complete results |
| [validation/semantic.py](validation/semantic.py) | Deterministic semantic validation (`check`, `Registry`) |
| [validation/graph.py](validation/graph.py) | Cycle detection and `governing_context` |
| [persistence.py](persistence.py) | Artifact filenames, atomic JSON writes, omitted optional fields, loading 2.3–2.5 results |
| [graph_db.py](graph_db.py) | Validate a result directory and load it into LadybugDB |
| [bedrock.py](bedrock.py) | Bedrock Converse call with forced tool use and no retries |
| [cli.py](cli.py) | The `run` (alias `extract`) and `build-db` commands |

Dependency direction: `schemas` ← `validation`, `persistence`, `prompts`, `source`, `evidence` ←
`extraction` (also uses a provider-agnostic sender) and `graph_db` ← `cli`. A schema module never
imports extraction, prompts, persistence, providers, the database or the CLI.
The lifecycle is source indexing → extraction → response validation → repair → reconciliation →
result assembly → persistence; `build-db` then reads the files back (`persistence`), validates
them (`validation`) and projects them into the graph (`graph_db`, tables from `schemas/graph/graph.py`).

`models.py`, `protocol.py` and `extract.py` only re-export names from their new homes, so old
imports keep working, as do the legacy `p2g.rule_extraction.src.*` paths (aliased in
`p2g/rule_extraction/__init__.py`). Results written with schema 2.3 and 2.4 still load; the persisted
`schema_version` and the protocol version did not change with this layout.

### Schemas

Persisted schemas describe what a run writes; protocol schemas describe what the model returns.
They share records where the meaning is identical (`Condition`, `Entity`, `Scope`, `Bundle`,
`Claim`, `Calculation`) and differ where it is not: a proposal cites `lines`, a persisted record
holds `original_line` text. Module paths in the table are relative to `schemas/kg_extraction/` (`graph.py` is `schemas/graph/`).

| Schema | Purpose | Owning module | Output artifact |
| --- | --- | --- | --- |
| `RulesFile` / `Rule` | Rules with condition tree, branch, action, event | `schemas/result.py`, `rule.py` | `atomic-rules.json` |
| `ConditionsFile` / `Condition` | Atomic checks | `schemas/result.py`, `condition.py` | `conditions.json` |
| `InformationFile` / `Information` | Definitions, examples, context, claims, calculations | `schemas/result.py`, `information.py` | `information.json` |
| `IssuesFile` / `Issue` | Items a human must review | `schemas/result.py`, `issue.py` | `issues.json` |
| `RelationsFile` / `Relation` | Ordered, parallel and information relations | `schemas/result.py`, `relation.py` | `relations.json` |
| `EntitiesFile` / `Entity` | Document-local entities | `schemas/result.py`, `entity.py` | `entities.json` |
| `BundlesFile` / `Scope`, `Bundle` | Scopes and semantic bundles | `schemas/result.py`, `bundle.py` | `bundles.json` |
| `RunManifest` | Calls, cost, discards, failures | `schemas/manifest.py` | `run-manifest.json` |
| `Result` | The complete result in memory | `schemas/result.py` | (all files above) |
| `Batch`, `Repair`, `Patch` | What the model returns per phase | `schemas/protocol.py` | `generated/protocol/*.schema.json` |
| `Request`, `Reply` | What the model receives; raw reply | `schemas/protocol.py` | none |
| `SCHEMA` | LadybugDB tables | `schemas/graph.py` | the `.lbdb` file |

### JSON Schemas

[schemas/generated/kg_extraction/](../schemas/generated/kg_extraction) holds one JSON Schema per persisted file
(`atomic-rules.schema.json`, ..., `run-manifest.schema.json`), one for `Result`
(`extraction-result.schema.json`) and the model-facing `protocol/batch`, `repair` and `patch`
schemas. They are generated from the Pydantic models, committed, and never written during a run.

```bash
python -m p2g.policy2knowledge export-schemas            # regenerate (add --only kg_extraction to limit)
python -m p2g.policy2knowledge export-schemas --check    # exit 1 and list stale files
```

`tests/kg_extraction/test_schemas.py` fails when a committed file is stale. JSON Schema cannot express the
checks that need several fields or records: operator/value compatibility, typed-value shape,
branch and inferred-rule shape, `inputs` matching an `expression`, bundle arity, and everything in
`validation/` (references, evidence lines, cycles, relation consistency). Those stay in Python.
The graph tables are DDL in `schemas/graph/graph.py`, not JSON Schema.

To add a field: add it to the model in `schemas/kg_extraction/` (optional with a default so older results still
load; list it in `persistence.OPTIONAL_FIELDS` when it should be omitted while empty), update the
prompt text if the model must supply it, run `export-schemas`, then the tests. To add a new
persisted file: add an envelope model to `schemas/kg_extraction/result.py`, register it in `persistence.py` and
`schema_export.py`.


## Tests

```bash
PYTHONPATH=agentflow-agentcore-runtime:.. .venv/bin/python -m pytest -q ../p2g/policy2knowledge/tests/
```

The tests are offline: a scripted fake model replaces Bedrock. They check the
mechanics, not extraction quality. Results still need human review.
