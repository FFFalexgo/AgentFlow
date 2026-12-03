"""Validate a rule-extraction result directory and load it into a LadybugDB graph.

The JSON files stay the source of truth; the database is a rebuildable query index.
Requires the `ladybug` package (imported only when building).
"""

from collections import Counter
import importlib.util
import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .models import (
    READABLE_SCHEMA_VERSIONS, SOURCE_KINDS, InformationRelation, OrderedRelation, ParallelGroup, Result,
    RunManifest, condition_ids, is_inferred,
)


FILES = {
    "rules": "atomic-rules.json", "conditions": "conditions.json", "information": "information.json",
    "issues": "issues.json", "relations": "relations.json",
}
ONTOLOGY_VALIDATOR = (
    Path(__file__).parents[1] / "ontology" / "information-to-ontology" / "scripts" / "validate_ontology.py"
)

SCHEMA = [
    "CREATE NODE TABLE Run(run_id STRING PRIMARY KEY, schema_version STRING, policy STRING, "
    "policy_sha256 STRING, model STRING, code_version STRING, ontology_namespace STRING)",
    "CREATE NODE TABLE Rule(rule_id STRING PRIMARY KEY, actor STRING, modality STRING, action STRING, "
    "condition_json STRING, branch STRING, source_lines INT64[], source_text STRING)",
    "CREATE NODE TABLE Condition(condition_id STRING PRIMARY KEY, subject STRING, operator STRING, value_json STRING)",
    "CREATE NODE TABLE Information(information_id STRING PRIMARY KEY, kind STRING, text STRING, "
    "source_lines INT64[], source_text STRING, unmapped_reason STRING)",
    "CREATE NODE TABLE Issue(issue_id STRING PRIMARY KEY, kind STRING, description STRING, "
    "source_lines INT64[], source_text STRING)",
    "CREATE NODE TABLE ParallelGroup(relation_id STRING PRIMARY KEY, source_lines INT64[], source_text STRING)",
    "CREATE NODE TABLE Concept(concept_id STRING PRIMARY KEY, label STRING, definition STRING, synonyms STRING[])",
    "CREATE NODE TABLE Property(property_id STRING PRIMARY KEY, label STRING, kind STRING, range_kind STRING, "
    "range_ref STRING, cardinality STRING, required BOOLEAN, unit STRING, definition STRING, relationship_type STRING)",
    "CREATE NODE TABLE Enumeration(enum_id STRING PRIMARY KEY, closed BOOLEAN)",
    "CREATE NODE TABLE EnumValue(value_id STRING PRIMARY KEY, label STRING)",
    "CREATE NODE TABLE Constraint(constraint_id STRING PRIMARY KEY, type STRING)",
    "CREATE NODE TABLE Reason(reason_id STRING PRIMARY KEY, text STRING)",
    "CREATE NODE TABLE Fact(fact_id STRING PRIMARY KEY, predicate STRING, value STRING, datatype STRING)",
    "CREATE NODE TABLE CompetencyQuestion(cq_id STRING PRIMARY KEY, text STRING)",
    "CREATE REL TABLE USES_CONDITION(FROM Rule TO Condition)",
    "CREATE REL TABLE PRECEDES(FROM Rule TO Rule, relation_id STRING, type STRING, via_condition STRING, "
    "branch STRING, source_lines INT64[])",
    "CREATE REL TABLE IN_GROUP(FROM Rule TO ParallelGroup)",
    "CREATE REL TABLE INFORMS(FROM Information TO Rule, FROM Information TO Information, relation_id STRING, "
    "type STRING, source_lines INT64[])",
    "CREATE REL TABLE CONCERNS(FROM Issue TO Rule, FROM Issue TO Information, FROM Issue TO Issue)",
    "CREATE REL TABLE SUBCLASS_OF(FROM Concept TO Concept)",
    "CREATE REL TABLE HAS_PROPERTY(FROM Concept TO Property)",
    "CREATE REL TABLE HAS_RANGE(FROM Property TO Concept, FROM Property TO Enumeration)",
    "CREATE REL TABLE INVERSE_OF(FROM Property TO Property)",
    "CREATE REL TABLE HAS_VALUE(FROM Enumeration TO EnumValue)",
    "CREATE REL TABLE ABOUT(FROM Constraint TO Concept, FROM Constraint TO Property, "
    "FROM Constraint TO Enumeration, FROM Constraint TO EnumValue)",
    "CREATE REL TABLE HAS_REASON(FROM Constraint TO Reason)",
    "CREATE REL TABLE REASON_USES(FROM Reason TO Property)",
    "CREATE REL TABLE REASON_CONDITION(FROM Reason TO Condition)",
    "CREATE REL TABLE REFERS_TO(FROM Rule TO Concept, FROM Rule TO Property, FROM Rule TO Enumeration, "
    "FROM Rule TO EnumValue)",
    "CREATE REL TABLE EVIDENCED_BY(FROM Concept TO Information, FROM Property TO Information, "
    "FROM Enumeration TO Information, FROM Constraint TO Information, FROM Fact TO Information, "
    "source_lines INT64[])",
]


class InvalidResult(ValueError):
    """The result directory breaks the 2.3/2.4 contract; `errors` lists every problem found."""

    def __init__(self, errors: list[str]):
        super().__init__(f"{len(errors)} validation error(s):\n" + "\n".join(errors))
        self.errors = errors


def _read(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _ontology_errors(ontology: dict[str, Any], result_dir: Path, schema_version: str) -> list[str]:
    spec = importlib.util.spec_from_file_location("validate_ontology", ONTOLOGY_VALIDATOR)
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)
    errors = validator.validate(ontology, result_dir)
    version = ontology.get("source", {}).get("information_schema_version")
    if version != schema_version:
        errors.append(f"ontology.json: source.information_schema_version is {version!r}, expected {schema_version!r}")
    return errors


def _reference_errors(result: Result) -> list[str]:
    rules = {r.rule_id: r for r in result.rules}
    conditions = {c.condition_id for c in result.conditions}
    information = {i.information_id: i for i in result.information}
    issues = {i.issue_id for i in result.issues}
    counts = Counter([*rules, *conditions, *information, *issues, *(r.relation_id for r in result.relations)])
    errors = [f"duplicate id: {i}" for i, n in counts.items() if n > 1]
    for rule in result.rules:
        missing = sorted(set(condition_ids(rule.condition)) - conditions)
        if missing:
            errors.append(f"{rule.rule_id}: unknown conditions {missing}")
    for issue in result.issues:
        missing = sorted(set(issue.item_ids) - set(rules) - set(information) - issues)
        if missing:
            errors.append(f"{issue.issue_id}: unknown items {missing}")
    for relation in result.relations:
        if isinstance(relation, ParallelGroup):
            ends = relation.members
        else:
            ends = [relation.from_, relation.to]
        missing = sorted(set(ends) - set(rules) - set(information))
        if missing:
            errors.append(f"{relation.relation_id}: unknown endpoints {missing}")
            continue
        gate = isinstance(relation, OrderedRelation) and relation.type == "conditional"
        inferred = [i for i in ends if is_inferred(i)]
        if inferred and not (gate and inferred == [relation.to]):
            errors.append(f"{relation.relation_id}: only a conditional relation may lead to inferred rule {inferred[0]}")
        if isinstance(relation, InformationRelation):
            kind = information[relation.from_].kind
            if kind not in SOURCE_KINDS[relation.type]:
                errors.append(f"{relation.relation_id}: {relation.type} cannot start at {kind} information")
        elif isinstance(relation, OrderedRelation) and relation.via_condition is not None:
            target = rules[relation.to]
            if relation.via_condition not in condition_ids(target.condition):
                errors.append(f"{relation.relation_id}: via_condition {relation.via_condition} is not in {relation.to}")
            # 2.3 files have no branch; an absent branch means "yes".
            elif (relation.branch or "yes") != (target.branch or "yes"):
                errors.append(f"{relation.relation_id}: branch {relation.branch} does not match {relation.to}")
    return errors


def load_result(result_dir: Path) -> tuple[Result, RunManifest, dict[str, Any] | None]:
    """Read and validate every file; raise InvalidResult listing all problems."""
    errors: list[str] = []
    data: dict[str, list] = {}
    versions: set[str] = set()
    for field, name in FILES.items():
        path = result_dir / name
        if not path.exists():
            errors.append(f"{name}: missing")
            continue
        content = _read(path)
        version = content.get("schema_version")
        if version not in READABLE_SCHEMA_VERSIONS:
            errors.append(f"{name}: schema_version is {version!r}, expected one of {list(READABLE_SCHEMA_VERSIONS)}")
        versions.add(version)
        data[field] = content.get(field, [])
    manifest_path = result_dir / "run-manifest.json"
    if not manifest_path.exists():
        errors.append("run-manifest.json: missing")
    if errors:
        raise InvalidResult(errors)
    try:
        result = Result.model_validate(data)
        manifest = RunManifest.model_validate(_read(manifest_path))
    except ValidationError as error:
        raise InvalidResult([str(error)]) from error
    if versions != {manifest.schema_version}:
        errors.append(f"run-manifest.json: schema_version is {manifest.schema_version!r}, result files are {sorted(map(str, versions))}")
    if manifest.status != "completed":
        errors.append(f"run-manifest.json: status is {manifest.status!r}, expected 'completed'")
    errors += _reference_errors(result)
    ontology_path = result_dir / "ontology.json"
    ontology = _read(ontology_path) if ontology_path.exists() else None
    if ontology is not None:
        errors += _ontology_errors(ontology, result_dir, manifest.schema_version)
    if errors:
        raise InvalidResult(errors)
    return result, manifest, ontology


def _lines(original_line: dict[str, str]) -> dict[str, Any]:
    numbers = sorted(original_line, key=int)
    return {
        "source_lines": [int(n) for n in numbers],
        "source_text": "\n".join(original_line[n] for n in numbers),
    }


class _Writer:
    """Inserts nodes and edges and counts them for the final integrity check."""

    def __init__(self, conn: Any):
        self.conn = conn
        self.expected: Counter[str] = Counter()
        self.labels: dict[str, tuple[str, str]] = {}

    def node(self, label: str, key: str, props: dict[str, Any]) -> None:
        names = ", ".join(f"{name}: ${name}" for name in props)
        self.conn.execute(f"CREATE (:{label} {{{names}}})", props)
        self.labels[props[key]] = (label, key)
        self.expected[label] += 1

    def edge(self, rel: str, start: str, end: str, props: dict[str, Any] | None = None) -> None:
        props = props or {}
        (a_label, a_key), (b_label, b_key) = self.labels[start], self.labels[end]
        names = ", ".join(f"{name}: ${name}" for name in props)
        body = f"{rel} {{{names}}}" if props else rel
        self.conn.execute(
            f"MATCH (a:{a_label} {{{a_key}: $start_id}}), (b:{b_label} {{{b_key}: $end_id}}) "
            f"CREATE (a)-[:{body}]->(b)",
            {**props, "start_id": start, "end_id": end},
        )
        self.expected[rel] += 1

    def check_counts(self) -> None:
        for table, expected in self.expected.items():
            pattern = f"()-[x:{table}]->()" if table.isupper() else f"(x:{table})"
            actual = self.conn.execute(f"MATCH {pattern} RETURN count(x)").get_next()[0]
            if actual != expected:
                raise RuntimeError(f"{table}: wrote {actual}, expected {expected}")


def _write_result(w: _Writer, result: Result) -> None:
    for c in result.conditions:
        w.node("Condition", "condition_id", {
            "condition_id": c.condition_id, "subject": c.subject, "operator": c.operator,
            "value_json": json.dumps(c.value),
        })
    for i in result.information:
        w.node("Information", "information_id", {
            "information_id": i.information_id, "kind": i.kind, "text": i.text, **_lines(i.original_line),
        })
    for r in result.rules:
        condition = None if r.condition is None else r.condition if isinstance(r.condition, str) \
            else r.condition.model_dump(mode="json", by_alias=True)
        w.node("Rule", "rule_id", {
            "rule_id": r.rule_id, "actor": r.action.actor, "modality": r.action.modality, "action": r.action.do,
            "condition_json": json.dumps(condition), "branch": r.branch, **_lines(r.original_line),
        })
        for cid in dict.fromkeys(condition_ids(r.condition)):
            w.edge("USES_CONDITION", r.rule_id, cid)
    for q in result.issues:
        w.node("Issue", "issue_id", {
            "issue_id": q.issue_id, "kind": q.kind, "description": q.description, **_lines(q.original_line),
        })
        for item in dict.fromkeys(q.item_ids):
            w.edge("CONCERNS", q.issue_id, item)
    for rel in result.relations:
        lines = _lines(rel.original_line)
        if isinstance(rel, ParallelGroup):
            w.node("ParallelGroup", "relation_id", {"relation_id": rel.relation_id, **lines})
            for member in rel.members:
                w.edge("IN_GROUP", member, rel.relation_id)
        elif isinstance(rel, OrderedRelation):
            w.edge("PRECEDES", rel.from_, rel.to, {
                "relation_id": rel.relation_id, "type": rel.type, "via_condition": rel.via_condition,
                "branch": rel.branch, "source_lines": lines["source_lines"],
            })
        else:
            w.edge("INFORMS", rel.from_, rel.to, {
                "relation_id": rel.relation_id, "type": rel.type, "source_lines": lines["source_lines"],
            })


def _write_ontology(w: _Writer, ontology: dict[str, Any]) -> None:
    for q in ontology.get("competency_questions", []):
        w.node("CompetencyQuestion", "cq_id", {"cq_id": q["cq_id"], "text": q["text"]})
    for c in ontology.get("concepts", []):
        w.node("Concept", "concept_id", {
            "concept_id": c["concept_id"], "label": c["label"], "definition": c.get("definition"),
            "synonyms": c.get("synonyms") or [],
        })
    for e in ontology.get("enumerations", []):
        w.node("Enumeration", "enum_id", {"enum_id": e["enum_id"], "closed": e["closed"]})
        for v in e["values"]:
            w.node("EnumValue", "value_id", {"value_id": v["value_id"], "label": v.get("label")})
            w.edge("HAS_VALUE", e["enum_id"], v["value_id"])
    for p in ontology.get("properties", []):
        w.node("Property", "property_id", {
            "property_id": p["property_id"], "label": p["label"], "kind": p["kind"],
            "range_kind": p["range_kind"], "range_ref": p["range_ref"], "cardinality": p["cardinality"],
            "required": p.get("required"), "unit": p.get("unit"), "definition": p.get("definition"),
            "relationship_type": p.get("relationship_type"),
        })
    for c in ontology.get("concepts", []):
        if c.get("subclass_of"):
            w.edge("SUBCLASS_OF", c["concept_id"], c["subclass_of"])
    for p in ontology.get("properties", []):
        w.edge("HAS_PROPERTY", p["domain"], p["property_id"])
        if p["range_kind"] in ("concept", "enum"):
            w.edge("HAS_RANGE", p["property_id"], p["range_ref"])
        if p.get("inverse_of"):
            w.edge("INVERSE_OF", p["property_id"], p["inverse_of"])
    for c in ontology.get("constraints", []):
        w.node("Constraint", "constraint_id", {"constraint_id": c["constraint_id"], "type": c["type"]})
        w.edge("ABOUT", c["constraint_id"], c["about"])
        for r in c.get("reasons", []):
            w.node("Reason", "reason_id", {"reason_id": r["reason_id"], "text": r.get("text")})
            w.edge("HAS_REASON", c["constraint_id"], r["reason_id"])
            for used in r.get("uses", []):
                w.edge("REASON_USES", r["reason_id"], used)
            for cid in r.get("condition_ids", []):
                w.edge("REASON_CONDITION", r["reason_id"], cid)
    for f in ontology.get("facts", []):
        w.node("Fact", "fact_id", {
            "fact_id": f["fact_id"], "predicate": f["predicate"], "value": str(f["value"]),
            "datatype": f.get("datatype"),
        })
    for ref in ontology.get("rule_references", []):
        for target in dict.fromkeys(ref.get("refers_to", [])):
            w.edge("REFERS_TO", ref["rule_id"], target)
    evidenced = [
        *(("concept_id", x) for x in ontology.get("concepts", [])),
        *(("property_id", x) for x in ontology.get("properties", [])),
        *(("enum_id", x) for x in ontology.get("enumerations", [])),
        *(("constraint_id", x) for x in ontology.get("constraints", [])),
        *(("fact_id", x) for x in ontology.get("facts", [])),
    ]
    for key, element in evidenced:
        for ev in element.get("evidence", []):
            w.edge("EVIDENCED_BY", element[key], ev["information_id"], {"source_lines": ev["lines"]})
    for u in ontology.get("unmapped", []):
        w.conn.execute(
            "MATCH (i:Information {information_id: $id}) SET i.unmapped_reason = $reason",
            {"id": u["information_id"], "reason": u["reason"]},
        )


def build(result_dir: Path, db_path: Path) -> dict[str, int]:
    """Validate RESULT_DIR, then create a new LadybugDB database at DB_PATH; return row counts."""
    if db_path.exists():
        raise FileExistsError(f"{db_path} already exists; choose a new path")
    result, manifest, ontology = load_result(result_dir)
    import ladybug as lb

    db = lb.Database(str(db_path))
    conn = lb.Connection(db)
    built = False
    try:
        for statement in SCHEMA:
            conn.execute(statement)
        writer = _Writer(conn)
        writer.node("Run", "run_id", {
            "run_id": result_dir.name, "schema_version": manifest.schema_version,
            "policy": manifest.source.path if manifest.source else None,
            "policy_sha256": manifest.source.sha256 if manifest.source else None,
            "model": manifest.model, "code_version": manifest.code_version,
            "ontology_namespace": ontology["namespace"] if ontology else None,
        })
        _write_result(writer, result)
        if ontology is not None:
            _write_ontology(writer, ontology)
        writer.check_counts()
        built = True
    finally:
        conn.close()
        db.close()
        if not built:
            for path in (db_path, db_path.with_name(db_path.name + ".wal")):
                path.unlink(missing_ok=True)
    return dict(writer.expected)
