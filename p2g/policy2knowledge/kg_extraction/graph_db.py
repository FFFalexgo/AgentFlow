"""Validate a rule-extraction result directory and load it into a LadybugDB graph.

The JSON files stay the source of truth; the database is a rebuildable query index.
Requires the `ladybug` package (imported only when building).
"""

from collections import Counter
import importlib.util
import json
from pathlib import Path
from typing import Any

from .persistence import ONTOLOGY_FILE, InvalidResult, read_json, read_result
from ..schemas.kg_extraction.condition import condition_ids
from ..schemas.kg_extraction.entity import AttributeRef, Operand, TypedValue
from ..schemas.graph.graph import SCHEMA
from ..schemas.kg_extraction.manifest import RunManifest
from ..schemas.kg_extraction.relation import OrderedRelation, ParallelGroup
from ..schemas.kg_extraction.result import Result
from ..schemas.common.source import Evidence
from .validation.references import result_errors


ONTOLOGY_VALIDATOR = (
    Path(__file__).parent / "legacy" / "information-to-ontology" / "scripts" / "validate_ontology.py"
)

def _ontology_errors(ontology: dict[str, Any], result_dir: Path, schema_version: str) -> list[str]:
    spec = importlib.util.spec_from_file_location("validate_ontology", ONTOLOGY_VALIDATOR)
    validator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(validator)
    errors = validator.validate(ontology, result_dir)
    version = ontology.get("source", {}).get("information_schema_version")
    if version != schema_version:
        errors.append(f"ontology.json: source.information_schema_version is {version!r}, expected {schema_version!r}")
    return errors


def _read_validated(result_dir: Path) -> tuple[Result, RunManifest, list[str]]:
    result, manifest, errors = read_result(result_dir)
    return result, manifest, errors + result_errors(result, manifest.source.line_count if manifest.source else None)


def load_extraction(result_dir: Path) -> tuple[Result, RunManifest]:
    """Read and validate the extraction files only; a neighboring ontology.json is never read."""
    result, manifest, errors = _read_validated(result_dir)
    if errors:
        raise InvalidResult(errors)
    return result, manifest


def load_result(result_dir: Path) -> tuple[Result, RunManifest, dict[str, Any] | None]:
    """Read and validate every file; raise InvalidResult listing all problems."""
    result, manifest, errors = _read_validated(result_dir)
    ontology_path = result_dir / ONTOLOGY_FILE
    ontology = read_json(ontology_path) if ontology_path.exists() else None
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
            "typed_value_json": None if c.typed_value is None else c.typed_value.model_dump_json(),
            "quantifier": c.quantifier, "period": c.period,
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
            if item.startswith(("R_", "I_", "Q_")):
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


class _Semantics:
    """Projects entities, events, claims, bundles, scopes and evidence from the JSON records.

    Open-vocabulary predicates and roles are stored as property values, never as table or edge names.
    """

    def __init__(self, w: _Writer):
        self.w = w
        self.count = 0

    def _next(self, prefix: str, owner: str) -> str:
        self.count += 1
        return f"{prefix}_{self.count}_{owner}"

    def evidence(self, owner: str, entries: list[Evidence], role: str | None = None) -> None:
        for entry in entries:
            evidence_id = self._next("EVD", owner)
            span = entry.span or [None, None]
            self.w.node("Evidence", "evidence_id", {
                "evidence_id": evidence_id, "line": entry.line, "mention": entry.mention, "span_start": span[0],
                "span_end": span[1], "unresolved": entry.unresolved, "heading": entry.heading,
                "table_row": entry.row, "table_column": entry.column, "list_item": entry.item, "unit_id": entry.unit_id,
            })
            self.w.edge("EVIDENCED_BY", owner, evidence_id, {"source_lines": [entry.line], "role": role})

    def operand(self, rel: str, owner: str, operand: Operand, props: dict[str, Any] | None = None) -> None:
        props = props or {}
        if isinstance(operand, TypedValue):
            literal_id = self._next("LIT", owner)
            self.w.node("Literal", "literal_id", {
                "literal_id": literal_id, "kind": operand.kind, "unit": operand.unit,
                "value_json": json.dumps(operand.values if operand.values is not None else operand.value),
            })
            self.w.edge(rel, owner, literal_id, props)
        elif isinstance(operand, AttributeRef):
            self.w.edge(rel, owner, operand.entity_id, {**props, "attribute": operand.attribute})
        else:
            self.w.edge(rel, owner, operand, props)

    def scope(self, owner: str, scope_id: str | None) -> None:
        if scope_id is not None:
            self.w.edge("IN_SCOPE", owner, scope_id)

    def condition_tree(self, owner: str, tree: Any) -> None:
        for condition_id in dict.fromkeys(condition_ids(tree)):
            self.w.edge("HAS_CONDITION", owner, condition_id)

    def write(self, result: Result) -> None:
        w = self.w
        for e in result.entities:
            w.node("Entity", "entity_id", {
                "entity_id": e.entity_id, "label": e.label, "kind": e.kind, "type_hint": e.type_hint,
                "aliases": e.aliases,
            })
        for s in result.scopes:
            w.node("Scope", "scope_id", {"scope_id": s.scope_id, "kind": s.kind, "label": s.label, "value": s.value})
        for b in result.bundles:
            w.node("SemanticBundle", "bundle_id", {
                "bundle_id": b.bundle_id, "kind": b.kind, "operator": b.operator, "count": b.count, "label": b.label,
            })
        for i in result.information:
            for c in i.claims:
                w.node("Claim", "claim_id", {
                    "claim_id": c.claim_id, "claim_type": c.claim_type, "predicate": c.predicate,
                    "source_predicate": c.source_predicate, "condition_status": c.condition_status,
                    "condition_json": json.dumps(None if c.condition is None else c.condition if isinstance(c.condition, str)
                                                 else c.condition.model_dump(mode="json", by_alias=True)),
                    "period": c.period,
                })
            for c in i.calculations:
                w.node("Calculation", "calculation_id", {
                    "calculation_id": c.calculation_id, "outcome": c.outcome, "unit": c.unit, "rounding": c.rounding,
                    "period": c.period, "expression_json": None if c.expression is None else c.expression.model_dump_json(),
                    "condition_json": json.dumps(None if c.condition is None else c.condition if isinstance(c.condition, str)
                                                 else c.condition.model_dump(mode="json", by_alias=True)),
                })
        for e in result.entities:
            self.scope(e.entity_id, e.scope_id)
            self.evidence(e.entity_id, e.evidence)
            for target in e.ranges_over:
                w.edge("RANGES_OVER", e.entity_id, target)
        for s in result.scopes:
            self.scope(s.scope_id, s.parent_id)
            if s.entity_id:
                w.edge("SCOPES_ENTITY", s.scope_id, s.entity_id)
            for variable in s.variables:
                w.edge("DECLARES", s.scope_id, variable)
            self.evidence(s.scope_id, s.evidence)
        for c in result.conditions:
            for scope_id in c.scope_ids:
                self.scope(c.condition_id, scope_id)
            self.evidence(c.condition_id, c.evidence)
            for side, ref in (("subject", c.subject_ref), ("value", c.value_ref)):
                if ref is not None:
                    self.operand("CONDITION_REFERS", c.condition_id, ref, {"side": side, "attribute": None})
            if c.typed_value is not None:
                self.operand("CONDITION_REFERS", c.condition_id, c.typed_value, {"side": "value", "attribute": None})
        for r in result.rules:
            self.scope(r.rule_id, r.scope_id)
            if r.event is None:
                continue
            event_id = f"EV_{r.rule_id}"
            w.node("Event", "event_id", {
                "event_id": event_id, "predicate": r.event.predicate, "source_text": r.event.source_text,
                "negated": r.event.negated, "temporal": r.event.temporal,
            })
            w.edge("HAS_EVENT", r.rule_id, event_id)
            for p in r.event.participants:
                self.operand("HAS_PARTICIPANT", event_id, p.target, {"role": p.role, "attribute": None, "qualifiers": p.qualifiers})
                if p.evidence is not None:
                    self.evidence(event_id, [p.evidence], p.role)
        for i in result.information:
            for c in i.claims:
                w.edge("HAS_CLAIM", i.information_id, c.claim_id)
                self.operand("HAS_SUBJECT", c.claim_id, c.subject, {"attribute": None})
                if c.object is not None:
                    self.operand("HAS_OBJECT", c.claim_id, c.object, {"attribute": None})
                self.condition_tree(c.claim_id, c.condition)
                self.scope(c.claim_id, c.scope_id)
                self.evidence(c.claim_id, c.evidence)
            for c in i.calculations:
                w.edge("HAS_CALCULATION", i.information_id, c.calculation_id)
                self.operand("HAS_OUTPUT", c.calculation_id, c.output, {"attribute": None})
                for ref in c.inputs:
                    self.operand("HAS_INPUT", c.calculation_id, ref, {"attribute": None})
                self.condition_tree(c.calculation_id, c.condition)
                self.scope(c.calculation_id, c.scope_id)
                self.evidence(c.calculation_id, c.evidence)
        for b in result.bundles:
            self.scope(b.bundle_id, b.scope_id)
            self.evidence(b.bundle_id, b.evidence)
            member_rel = {"alternatives": "HAS_ALTERNATIVE", "exception": "HAS_EXCEPTION"}.get(b.kind, "HAS_MEMBER")
            for position, member in enumerate(b.members):
                if member.startswith("C_"):
                    w.edge("HAS_CONDITION", b.bundle_id, member)
                else:
                    w.edge(member_rel, b.bundle_id, member, {"position": position})
            for target in b.targets:
                w.edge("APPLIES_TO", b.bundle_id, target)
        for q in result.issues:
            for item in dict.fromkeys(q.item_ids):
                if not item.startswith(("R_", "I_", "Q_")):
                    w.edge("CONCERNS", q.issue_id, item)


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
            w.edge("EVIDENCED_BY", element[key], ev.get("rule_id") or ev["information_id"], {"source_lines": ev["lines"]})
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
        _Semantics(writer).write(result)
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
