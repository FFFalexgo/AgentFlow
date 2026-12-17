# Rule-Extraction Schema Summary (v2.5)

Sources: [schemas/](../schemas) (contracts, protocol in `schemas/kg_extraction/protocol.py`), [prompts/](prompts) (model instructions), [relationship_plan.md](relationship_plan.md).
Schema 2.3 and 2.4 results still load: every field added since 2.3 (`branch`, inferred rules, and the 2.5 semantic fields) is optional.

## 1. Result structure

A result has five lists: `rules`, `conditions`, `information`, `issues`, `relations`.
Every item carries `original_line` (`{line number: text}`) tying it to the source.
The first line number in an ID is the first source line the item cites.

| Item | ID pattern | Example |
|---|---|---|
| Rule | `R_L<line>_<nn>` (`_inf` suffix = inferred) | `R_L0159_02`, `R_L0159_03_inf` |
| Condition | `C_<line>_<nn>` | `C_0159_01` |
| Information | `I_L<line>_<nn>` | `I_L0040_01` |
| Issue | `Q_L<line>_<nn>` (`_00` is reserved for code) | `Q_L0200_01` |
| Relation | `E_L<line>_<nn>` | `E_L0159_01` |

## 2. Rules

One rule is one independently assessable obligation, prohibition, permission, calculation or check.

- `action`: `{actor, modality, do}`
  - `actor`: `agent` | `user` | `system`
  - `modality`: `must` | `must_not` | `should` | `should_not` | `may`. A may or should is never strengthened to must.
  - `do`: a short verb-first instruction. It never contains if/when/unless/after/before/only-if/even-if. Triggers go into conditions and order goes into relations.
- `condition`: a tree of operation expressions (see condition tree section), or `null` when nothing gates the rule. The condition terms are stored in `condition.json`.
- `branch`: `yes` (applies when the condition holds) or `no` (applies when it fails). It is `null` exactly when `condition` is `null`. A 2.3 rule with a condition and no branch means `yes`.
- `original_line`: the action line first, then the condition lines and inherited list introductions.

### Condition tree

- Leaf: a condition ID, such as `"C_0001_01"`.
- Groups are single-key objects: `{"all": [2+]}`, `{"any": [2+]}`, `{"not": tree}`.
- Leaves are condition IDs only, never rule, information or issue IDs.
- A rule's condition holds only the decision made directly before it. The relations carry earlier decisions on the path, so they are not repeated.
- Exceptions ("unless B", "even if B") are a separate check of B on the path to the action, never `{"all": [A, {"not": B}]}`.

### Decisions are check rules

- Each decision is its own rule: actor `agent`, modality `must`, `do` "check whether …".
- A gated action becomes the check plus the action, joined by a conditional relation.
- A procedure trigger ("To refuel data you should:") becomes a check whose yes branch leads to the first step.
- Every check has both branches. When the source states no action for a branch, an **inferred rule** fills it.
  - It has the `_inf` suffix, actor `agent`, modality `should` and `do` "do nothing".
  - It carries the check's condition and the branch it fills.
  - It ends its path and takes no outgoing relations.
- A check's condition is registered in the positive form the source states. The failed case is `branch: "no"`, never a negated twin.
- A rule's condition never contains the failure of the rule's own check.

## 3. Conditions (registry)

One atomic check, `subject operator value`, registered once and referenced by ID.

- `subject`: a short noun phrase with units and no instruction verbs or negation.
- `operator` and the `value` it accepts:
  - `equal`, `not_equal`: one string, number or boolean
  - `greater_than`, `greater_than_or_equal`, `less_than`, `less_than_or_equal`: a number, or a date or quantity as text
  - `one_of`, `not_one_of`: a non-empty list of strings
  - `exists`, `not_exists`: `null`
- Negative operators are used only when the source itself states the negative check.
- Duplicates merge by `(subject, operator, value)`, compared case-insensitively.
- Reuse a known ID only when the subject fits the new rule. Every new condition must be referenced by at least one rule.

## 4. Information

Content that prescribes nothing. Fields are `kind`, `text` (a short paraphrase) and `original_line`.

- `definition`: needed to apply a rule or condition. This covers meanings, limits, valid values and data-model descriptions.
- `example`: an instance or illustration.
- `context`: background that does not change how rules are applied. This covers capability statements, tool behaviour and reminders that repeat a rule.
- When unsure between definition and context, choose definition.
- A stated outcome is information, written as "When A happens, B will happen." It is not a rule.
- Labels such as "Important:" are not items. Their lines are cited with the items they introduce.

## 5. Issues

An ambiguity, missing reference or conflict that a human must decide.

- `kind`: `ambiguity` | `missing_reference` | `conflict` | `uncovered`. Code creates `uncovered` for lines no item accounts for.
- Other fields: `description`, `item_ids`, `original_line`.
- Defaults, precedence or rules are never invented for unknowns.

## 6. Relations (discriminated by `type`)

Relations are optional. A missing relation is better than a wrong one. The exception is the two branches of every check.

**Rule to rule**
- `sequential` (`from`, `to`): `from` happens before `to`. It has no `branch`.
- `conditional` (`from`, `to`, `via_condition`, `branch`): `from`'s result decides whether `to` applies.
  - `via_condition` is the condition in `to`'s condition that `from` settles.
  - `branch` is `to`'s branch.
  - Every check has a conditional relation to the target of each branch.
- `parallel` (`members`: 2+ rules): applied together, with no order between them.

**Information relations** (`from` is information)
- `defines`: definition to rule or information. It is required when a check compares against that definition.
- `exemplifies`: example to rule or information.
- `results_from`: definition or context outcome to the rule whose action causes it. The target must be a rule.
- `context`: context or definition to the rules it informs. The target must be a rule and never an inferred one.

**Never relate**
- The two branches of one check, or mutually exclusive alternatives or exceptions.
- Anything from an inferred rule.
- An information item to a rule that restates the same content.
- Items only because they share a heading or a condition.
- Rules to information.

No cycles.

## 7. Coverage

Every non-blank, non-heading line in focus must appear in the `original_line` of some rule, information item or issue. Relations do not count.

## 8. Run manifest

`RunManifest` fields:
- `schema_version`
- `status`: `running` | `completed` | `failed`
- `code_version`, `started_at`, `elapsed_seconds`
- `source`, `model`, `settings`, `counts`
- Token and cost totals
- `calls`: one per phase (`extract`, `repair`, `reconcile`), with `lines`, `seconds`, `input_tokens`, `output_tokens` and `cost_usd`
- `discarded`: `item_id`, `phase`, `reason`
- `failures`: `stage`, `error_type`, `message`

## 9. Extraction phases

- `extract`: emit new items for the focus lines in source order, referencing known conditions.
- `repair`: fix or discard only the failed items, and cover any uncovered lines.
- `reconcile`: review the whole result and return upserts and discards for duplicates, missed qualifiers, distant relations, branch coverage, `defines` and `context` completeness, and consistency across repeated sections.

---

# Ontology Schema (`ontology.json`, draft 0.1)

Sources: [information_ontology_plan.md](information_ontology_plan.md) (contract in section 4), [legacy/information-to-ontology/SKILL.md](legacy/information-to-ontology/SKILL.md) (conversion procedure), [validate_ontology.py](legacy/information-to-ontology/scripts/validate_ontology.py), and the graph-loading and merge sections of [README.md](README.md).

## 10. Purpose

- `ontology.json` is a typed domain model (TBox plus a few facts) derived from `information.json`.
- It lets the model be validated deterministically, loaded into a graph database or exported to RDF/OWL, and linked to rules, for example "which rules depend on `Line.status`?".
- `information.json` is unchanged and stays the evidence source.
- Instructions to the agent stay rules in `atomic-rules.json` and never go into the ontology.
- A manual conversion skill and a validator exist. The plan describes it as proposed and not yet a pipeline step.
- `build-db` validates `ontology.json` when it is present, and `merge` requires one per run.

## 11. Top-level structure

| Section | Contents |
|---|---|
| `schema_version`, `namespace` | Version and a short lowercase domain namespace, such as `telecom`. IDs are namespaced (`telecom:Line`) so several policies can share one database. |
| `source` | `policy`, `information_schema_version`, `run_id`. |
| `competency_questions` | `cq_id`, `text`. Questions the ontology must answer, typically 3 to 6. |
| `concepts` | Classes. |
| `properties` | Attributes and relationships. |
| `enumerations` | Closed value lists. |
| `constraints` | Descriptive statements that are always true about the domain. |
| `facts` | Concrete values, such as the current time. |
| `rule_references` | Links from rules to ontology terms. |
| `unmapped` | Information items that map to nothing, each with a reason. |

## 12. Elements

**Concept**
- `concept_id`, `label`, `definition`, `synonyms`
- `subclass_of`: only when the source supports "is a kind of". "Has" and "belongs to" are relationships.
- `evidence`

**Property**
- `property_id`, formatted as `ns:Concept.field`
- `domain`: the owning concept
- `kind`: `attribute` or `relationship`
- `range_kind`: `datatype`, `enum` or `concept`
- `range_ref`: the datatype name, or the ID of the enumeration or concept
  - Datatypes: `string`, `integer`, `decimal`, `boolean`, `date`, `datetime`, `year_month`
- `cardinality`: `one` or `many`
- `required`: `false` when the source says "(optional)" or "(if applicable)"
- `unit`: set when stated, such as GB or a currency
- Relationships also carry `relationship_type` (upper-snake, such as `HAS_LINE`) and `inverse_of`. Declare one direction only and set `inverse_of` on the other.
- Fields holding another thing's ID ("plan ID", "line IDs") become relationships. A concept's own ID stays an attribute.
- Parts with sub-fields, such as an address, become their own concept.

**Enumeration**
- `enum_id`, `closed`, `values[]` of `{value_id, label}` (for example `telecom:LineStatus.PendingActivation`), `evidence`
- Bound to a property through its `range_ref`, using `defines` relations in `relations.json`.

**Constraint**
- `constraint_id` (`AX_L<line>_<nn>`), `type` (for example `permitted_reasons`), `about` (an enum value or property)
- `reasons[]`: `{reason_id, text, uses: [properties], condition_ids: [C_*]}`
- Links to an existing `C_*` condition where one matches.

**Fact**
- `fact_id`, `predicate`, `value`, `datatype`, `evidence`

**Rule reference**
- `{rule_id, refers_to: [properties or enum values]}` for each rule that reads or changes a modelled term.
- For `results_from` outcomes, the property and value the outcome sets are added to the causing rule's `refers_to`.

**Evidence** (on every element)
- `{"information_id": …, "lines": […]}`, or `{"rule_id": …, "lines": […]}` for statements the extractor kept only in rules, such as thresholds or tier tables.
- `lines` cite the specific line for the element, not the whole item.
- Rule evidence never counts toward covering an information item.

## 13. Mapping from information

| Information pattern | Ontology element |
|---|---|
| `definition` listing parts ("X contains a, b, c") | One concept, plus one property per part |
| `definition` or constant listing allowed values | Enumeration |
| `definition` stating an always-true constraint | Constraint |
| `context` with a concrete value | Fact |
| `context` refining a property | Annotation or definition on that property |
| Outcome ("When A happens, B will happen") | Rule reference on the causing rule |
| Heading only | `unmapped`, with a reason |
| `defines` relation, information to information | Property range binding |

The converter reads `original_line`, not `text`, because `text` drops detail.

## 14. Validation

The validator checks that:
- IDs are unique and namespaced.
- Every reference resolves. This covers `domain`, `range_ref`, `subclass_of`, `inverse_of`, `about`, `uses` and `refers_to`.
- Relationships have a `relationship_type` and attributes do not.
- `subclass_of` has no cycles.
- Every evidence line appears in the cited item's `original_line`.
- Every information item is cited by some element or listed in `unmapped`.
- Every `rule_id` and `condition_id` exists in the extraction files.
- `source.information_schema_version` matches the result's schema version.

Whether a hierarchy or relationship name is semantically right needs human review.

## 15. Graph mapping (LadybugDB, via `build-db`)

- **Nodes:** `Concept`, `Property`, `Enumeration`, `EnumValue`, `Constraint`, `Reason`, `Fact`, `CompetencyQuestion`
- **Structure edges:** `SUBCLASS_OF`, `HAS_PROPERTY`, `HAS_RANGE`, `INVERSE_OF`, `HAS_VALUE`
- **Constraint edges:** `ABOUT`, `HAS_REASON`, `REASON_USES`, `REASON_CONDITION`
- **Rule link:** `REFERS_TO` (rule to ontology term)
- **Provenance:** `EVIDENCED_BY` (element to information item or rule, with `source_lines`)
- Unmapped items keep their reason in `Information.unmapped_reason`.
- RDF/OWL export is planned: concept to `owl:Class`, attribute to `owl:DatatypeProperty`, relationship to `owl:ObjectProperty`, enumeration to `skos:ConceptScheme`, evidence to `prov:wasDerivedFrom`.

## Schema 2.5 additions (shared semantic IR)

New IDs: entity `ENT_L<line>_<nn>`, scope `S_L<line>_<nn>`, bundle `B_L<line>_<nn>`, claim `CL_L<line>_<nn>`, calculation `CA_L<line>_<nn>`.
New files: `entities.json` (`entities`) and `bundles.json` (`scopes`, `bundles`); the manifest `counts` also lists `entities`, `scopes`, `bundles`, `events`, `claims`, `calculations`.
Added optional fields: `rule.event`, `rule.scope_id`; `condition.subject_ref / typed_value / value_ref / quantifier / period / scope_ids / evidence`; `information.claims`, `information.calculations`. Full description: [README](README.md#shared-semantic-ir-schema-25).

Before (2.4) and after (2.5) for the same condition and rule:

```json
{"condition_id": "C_0048_01", "subject": "salaried full time position duration", "operator": "greater_than_or_equal", "value": "2 years"}
```

```json
{"condition_id": "C_0048_01", "subject": "salaried full time position duration", "operator": "greater_than_or_equal", "value": "2 years",
 "subject_ref": {"entity_id": "ENT_L0048_03", "attribute": "employmentDuration"}, "quantifier": "each",
 "typed_value": {"kind": "quantity", "value": 2, "unit": "year"},
 "evidence": [{"line": 48, "mention": "minimum of 2 years", "span": [58, 76], "unresolved": false, "unit_id": "U12", "heading": "Policy > Eligibility"}]}
```

Unresolved claims: `claim.condition_status: "unresolved"` requires a final-result issue (any kind except `uncovered`) whose `item_ids` contains the claim ID. Missing: validation error (extraction run fails; `build-db` rejects). Present: kept, with a warning. Checked only on the final result, not during extraction or reconciliation, and not related to `evidence.unresolved`. 2.3/2.4 results have no claims and are unaffected.
