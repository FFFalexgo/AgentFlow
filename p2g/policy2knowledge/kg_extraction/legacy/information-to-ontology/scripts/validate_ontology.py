"""Validate ontology.json against an extraction result directory.

Usage: python validate_ontology.py RESULT_DIR [ONTOLOGY_JSON]

RESULT_DIR must contain information.json; atomic-rules.json and conditions.json are
used when present. ONTOLOGY_JSON defaults to RESULT_DIR/ontology.json. Prints one line
per error and exits 1 if any are found. The validation rules are described in
kg_extraction/SCHEMA_SUMMARY.md.
"""

import json
import sys
from collections import Counter
from pathlib import Path

DATATYPES = {"string", "integer", "decimal", "boolean", "date", "datetime", "year_month"}
RANGE_KINDS = {"datatype", "enum", "concept"}
CARDINALITIES = {"one", "many"}


def load(path: Path) -> dict:
    """Read a UTF-8 JSON artifact."""
    return json.loads(path.read_text(encoding="utf-8"))


def validate(ontology: dict, result_dir: Path) -> list[str]:
    """Check legacy ontology references and evidence against the extraction files."""
    errors: list[str] = []
    information = {i["information_id"]: i for i in load(result_dir / "information.json")["information"]}
    rules_path = result_dir / "atomic-rules.json"
    rules = {r["rule_id"]: r for r in load(rules_path)["rules"]} if rules_path.exists() else None
    conditions_path = result_dir / "conditions.json"
    condition_ids = None
    if conditions_path.exists():
        condition_ids = {c["condition_id"] for c in load(conditions_path)["conditions"]}
    namespace = ontology.get("namespace")
    if not namespace:
        errors.append("namespace is missing")
    prefix = f"{namespace}:"

    concepts = {c["concept_id"]: c for c in ontology.get("concepts", [])}
    properties = {p["property_id"]: p for p in ontology.get("properties", [])}
    enums = {e["enum_id"]: e for e in ontology.get("enumerations", [])}
    enum_values = {v["value_id"] for e in enums.values() for v in e["values"]}
    constraints = ontology.get("constraints", [])
    facts = ontology.get("facts", [])

    all_ids = Counter(
        [c["concept_id"] for c in ontology.get("concepts", [])]
        + [p["property_id"] for p in ontology.get("properties", [])]
        + [e["enum_id"] for e in ontology.get("enumerations", [])]
        + [v["value_id"] for e in enums.values() for v in e["values"]]
        + [c["constraint_id"] for c in constraints]
        + [r["reason_id"] for c in constraints for r in c.get("reasons", [])]
        + [f["fact_id"] for f in facts]
        + [q["cq_id"] for q in ontology.get("competency_questions", [])]
    )
    errors += [f"duplicate id: {i}" for i, n in all_ids.items() if n > 1]
    for i in [*concepts, *properties, *enums, *enum_values]:
        if not i.startswith(prefix):
            errors.append(f"{i}: id must start with '{prefix}'")
    for eid, e in enums.items():
        if not e["values"]:
            errors.append(f"{eid}: enumeration has no values")

    for cid, c in concepts.items():
        parent = c.get("subclass_of")
        if parent is not None and parent not in concepts:
            errors.append(f"{cid}: subclass_of {parent} does not exist")
        seen, current = {cid}, parent
        while current in concepts:
            if current in seen:
                errors.append(f"{cid}: subclass_of cycle")
                break
            seen.add(current)
            current = concepts[current].get("subclass_of")

    for pid, p in properties.items():
        if p.get("domain") not in concepts:
            errors.append(f"{pid}: domain {p.get('domain')} does not exist")
        if p.get("cardinality") not in CARDINALITIES:
            errors.append(f"{pid}: cardinality must be one of {sorted(CARDINALITIES)}")
        kind, range_kind, range_ref = p.get("kind"), p.get("range_kind"), p.get("range_ref")
        if range_kind not in RANGE_KINDS:
            errors.append(f"{pid}: range_kind must be one of {sorted(RANGE_KINDS)}")
        elif range_kind == "datatype" and range_ref not in DATATYPES:
            errors.append(f"{pid}: unknown datatype {range_ref}")
        elif range_kind == "enum" and range_ref not in enums:
            errors.append(f"{pid}: enumeration {range_ref} does not exist")
        elif range_kind == "concept" and range_ref not in concepts:
            errors.append(f"{pid}: concept {range_ref} does not exist")
        if kind == "relationship":
            if range_kind != "concept":
                errors.append(f"{pid}: relationship range_kind must be 'concept'")
            if not p.get("relationship_type"):
                errors.append(f"{pid}: relationship needs relationship_type")
            inverse = p.get("inverse_of")
            if inverse is not None and properties.get(inverse, {}).get("kind") != "relationship":
                errors.append(f"{pid}: inverse_of {inverse} is not a relationship")
        elif kind == "attribute":
            if range_kind == "concept":
                errors.append(f"{pid}: attribute cannot have a concept range")
            if p.get("relationship_type") or p.get("inverse_of"):
                errors.append(f"{pid}: attribute cannot have relationship_type or inverse_of")
        else:
            errors.append(f"{pid}: kind must be 'attribute' or 'relationship'")

    referable = set(concepts) | set(properties) | set(enums) | enum_values
    for c in constraints:
        if c.get("about") not in referable:
            errors.append(f"{c['constraint_id']}: about {c.get('about')} does not exist")
        for r in c.get("reasons", []):
            for used in r.get("uses", []):
                if used not in properties:
                    errors.append(f"{r['reason_id']}: uses {used} is not a property")
            for cond in r.get("condition_ids", []):
                if condition_ids is not None and cond not in condition_ids:
                    errors.append(f"{r['reason_id']}: condition {cond} not in conditions.json")

    for ref in ontology.get("rule_references", []):
        if rules is not None and ref["rule_id"] not in rules:
            errors.append(f"rule_references: {ref['rule_id']} not in atomic-rules.json")
        for target in ref.get("refers_to", []):
            if target not in referable:
                errors.append(f"rule_references {ref['rule_id']}: {target} does not exist")

    cited: set[str] = set()
    evidenced = (
        [*concepts.items(), *properties.items(), *enums.items()]
        + [(c["constraint_id"], c) for c in constraints] + [(f["fact_id"], f) for f in facts]
    )
    for element_id, element in evidenced:
        if not element.get("evidence"):
            errors.append(f"{element_id}: evidence is missing")
        for ev in element.get("evidence", []):
            if ("information_id" in ev) == ("rule_id" in ev):
                errors.append(f"{element_id}: evidence must cite exactly one information_id or rule_id")
                continue
            if "rule_id" in ev:
                source_id = ev["rule_id"]
                source = rules.get(source_id) if rules is not None else None
            else:
                source_id = ev["information_id"]
                source = information.get(source_id)
                cited.add(source_id)
            if source is None:
                errors.append(f"{element_id}: evidence source {source_id} does not exist")
                continue
            if not ev.get("lines"):
                errors.append(f"{element_id}: evidence for {source_id} cites no lines")
                continue
            missing = [n for n in ev["lines"] if str(n) not in source["original_line"]]
            if missing:
                errors.append(f"{element_id}: lines {missing} not in {source_id} original_line")

    unmapped = ontology.get("unmapped", [])
    for u in unmapped:
        if u["information_id"] not in information:
            errors.append(f"unmapped: {u['information_id']} does not exist")
        if not u.get("reason"):
            errors.append(f"unmapped: {u['information_id']} needs a reason")
    unmapped_ids = {u["information_id"] for u in unmapped}
    for iid in information:
        if iid not in cited and iid not in unmapped_ids:
            errors.append(f"{iid}: neither cited as evidence nor listed in unmapped")
    return errors


def main() -> int:
    """Validate a result directory from the command line."""
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        return 2
    result_dir = Path(sys.argv[1])
    ontology_path = Path(sys.argv[2]) if len(sys.argv) == 3 else result_dir / "ontology.json"
    errors = validate(load(ontology_path), result_dir)
    for error in errors:
        print(error)
    print(f"{len(errors)} error(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
