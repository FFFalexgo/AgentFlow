---
name: information-to-ontology
description: 'Convert rule-extraction information.json into a typed ontology.json (concepts, properties, enumerations, constraints, facts, rule references) with line-level evidence, then validate it. Use when building an ontology, domain model, knowledge graph schema, or Neo4j/OWL-ready model from p2g/rule_extraction results.'
argument-hint: 'Path to a rule_extraction result directory, e.g. p2g/rule_extraction/result/<run>'
---

# Information to Ontology

Turns a rule-extraction result directory into `ontology.json`, a typed domain model
in which every element cites the source lines it came from.

The output contract, background and rationale are in
[information_ontology_plan.md](../../information_ontology_plan.md)
(section 4 is the contract). Read it before the first conversion. This file only
covers the procedure.

## Inputs

A result directory containing `information.json` and, when available,
`relations.json`, `atomic-rules.json`, `conditions.json` and `issues.json`.

## Output

`<result-dir>/ontology.json`. Never modify the extraction files.

## Procedure

1. **Read the inputs.**
   - Use each information item's `original_line`, not `text`; `text` drops detail.
   - Read `issues.json` first and do not resolve listed conflicts silently.

2. **Set the header.**
   - Choose `namespace`: a short lowercase domain name, such as `telecom`.
   - Fill `source` with the policy, the information schema version and the run ID.
   - Write 3–6 `competency_questions`: questions the ontology must answer.

3. **Classify each information item** (plan section 3):

   | Pattern | Produces |
   | --- | --- |
   | `definition` listing parts ("X contains a, b, c") | Concept plus one property per part |
   | `constant` / `definition` listing allowed values | Enumeration |
   | Descriptive statement that is always true | Constraint |
   | `context` with a concrete value | Fact |
   | `context` refining a property | `definition` text on that property |
   | Outcome ("When A happens, B will happen") that starts a `results_from` | Rule reference on the causing rule (step 7); a constraint only if it always holds |
   | Heading only ("Important:", "Steps to…") | `unmapped` with a reason |

4. **Build concepts and properties.**
   - Use one property per listed part, citing that part's own line in `evidence.lines`.
   - Fields that hold another thing's ID ("plan ID", "line IDs") are **relationships**
     with `range_kind: "concept"`, not string attributes. A concept's own ID stays an
     attribute.
   - Parts with sub-fields ("address (street, city, …)") become their own concept.
   - Add `subclass_of` only when the text supports "is a kind of". "Belongs to" or
     "has" is a relationship, never a subclass.
   - Give each relationship an upper-snake `relationship_type`, such as `HAS_LINE`.
     Declare one direction and set `inverse_of` on the other.
   - Set `unit` when stated (GB, currency), plus `cardinality` (`one`/`many`) and
     `required`. Use "(optional)" or "(if applicable)" in the source as the signal
     for `required: false`.

5. **Build enumerations.**
   - Give each value an ID, such as `telecom:LineStatus.PendingActivation`.
   - Use `defines` relations in `relations.json` to link an enumeration to the
     property it constrains (its `range_ref`).

6. **Build constraints.**
   - Include only descriptive statements ("a line can be suspended when…").
     Instructions to the agent stay rules and are never copied here.
   - In each reason, list the properties it `uses`.
   - Link to an existing `C_*` condition in `conditions.json` where one matches.

7. **Add rule references.**
   - For each rule in `atomic-rules.json` that reads or changes a modelled property or
     value, add `{rule_id, refers_to: [...]}`.
   - Use `defines` relations whose target is a rule as the starting point.
   - For each `results_from` relation, add the property and value the outcome sets
     (e.g. `Bill.status`, `BillStatus.Paid`) to the causing rule's `refers_to`. An
     outcome item used only this way goes in `unmapped` with the reason
     "outcome of <rule_id>, kept in results_from".

8. **Account for every information item.** Each item must be cited as evidence by at
   least one element or listed in `unmapped` with a reason.

9. **Validate.**

   ```bash
   service/.venv/bin/python p2g/rule_extraction/ontology/information-to-ontology/scripts/validate_ontology.py <result-dir>
   ```

   Fix every error and re-run until it reports `0 error(s)`.

10. **Report** to the user:
    - counts by element type,
    - unmapped items,
    - modelling decisions that need human review (hierarchy, relationship names,
      constraints),
    - source problems found, such as a stated count that differs from the listed
      values.

## Rules

- Do not invent concepts, values or relationships the source does not support. If the
  structure is genuinely ambiguous, record the choice in the report.
- Keep the source wording in `label`; put normalised IDs in the `*_id` fields.
- Stay within the plan's contract. If a new field seems necessary, update the plan
  first.
