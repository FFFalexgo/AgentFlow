"""Offline tests for validating a result directory (schema 2.3 or 2.4) and loading it into LadybugDB."""

import json
from pathlib import Path

import pytest

from p2g.policy2knowledge.kg_extraction.cli import main
from p2g.policy2knowledge.kg_extraction.graph_db import InvalidResult, build, load_result


LINES = {
    "1": "A line is a phone line, which is a kind of asset.",
    "2": "Background: the company serves many customers.",
    "3": "If the line is suspended, the agent must ask the user to reboot.",
    "4": "Then the agent must record the status.",
    "5": "The agent must verify identity and check the bill.",
}
EVIDENCE = [{"information_id": "I_L0001_01", "lines": [1]}]


def line(*numbers: int) -> dict[str, str]:
    return {str(n): LINES[str(n)] for n in numbers}


def rule(rid: str, n: int, do: str, condition: object = None) -> dict:
    return {
        "rule_id": rid, "original_line": line(n), "condition": condition,
        "action": {"actor": "agent", "modality": "must", "do": do},
    }


def write_result(directory: Path, *, ontology: bool = True, version: str = "2.3") -> Path:
    directory.mkdir()
    files = {
        "atomic-rules.json": {"rules": [
            rule("R_L0003_01", 3, "ask the user to reboot", "C_0003_01"),
            rule("R_L0004_01", 4, "record the status"),
            rule("R_L0005_01", 5, "verify identity"),
            rule("R_L0005_02", 5, "check the bill"),
        ]},
        "conditions.json": {"conditions": [
            {"condition_id": "C_0003_01", "subject": "line status", "operator": "equal", "value": "Suspended"},
        ]},
        "information.json": {"information": [
            {"information_id": "I_L0001_01", "kind": "definition", "text": "A line is an asset.", "original_line": line(1)},
            {"information_id": "I_L0002_01", "kind": "context", "text": "Many customers.", "original_line": line(2)},
        ]},
        "issues.json": {"issues": [
            {"issue_id": "Q_L0005_01", "kind": "ambiguity", "description": "Which bill?",
             "item_ids": ["R_L0005_02"], "original_line": line(5)},
        ]},
        "relations.json": {"relations": [
            {"relation_id": "E_L0001_01", "type": "defines", "from": "I_L0001_01", "to": "R_L0003_01",
             "original_line": line(1)},
            {"relation_id": "E_L0002_01", "type": "results_from", "from": "I_L0002_01", "to": "R_L0004_01",
             "original_line": line(2)},
            {"relation_id": "E_L0004_01", "type": "sequential", "from": "R_L0003_01", "to": "R_L0004_01",
             "original_line": line(4)},
            {"relation_id": "E_L0005_01", "type": "parallel", "members": ["R_L0005_01", "R_L0005_02"],
             "original_line": line(5)},
        ]},
    }
    for name, content in files.items():
        (directory / name).write_text(json.dumps({"schema_version": version, **content}), encoding="utf-8")
    manifest = {
        "schema_version": version, "status": "completed", "code_version": "test", "started_at": "2026-01-01T00:00:00Z",
        "elapsed_seconds": 1.0,
        "source": {"path": "policy.md", "sha256": "0" * 64, "encoding": "utf-8", "line_count": 5},
        "model": "fake", "settings": {}, "counts": {}, "input_tokens": None, "output_tokens": None,
        "cost_usd": None, "calls": [], "discarded": [], "failures": [],
    }
    (directory / "run-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if ontology:
        source = {**ONTOLOGY["source"], "information_schema_version": version}
        (directory / "ontology.json").write_text(json.dumps({**ONTOLOGY, "source": source}), encoding="utf-8")
    return directory


ONTOLOGY = {
    "schema_version": "0.1", "namespace": "t",
    "source": {"policy": "policy.md", "policy_sha256": "0" * 64, "information_schema_version": "2.3", "run_id": "run"},
    "competency_questions": [{"cq_id": "CQ_01", "text": "Which rules refer to a line?"}],
    "concepts": [
        {"concept_id": "t:Asset", "label": "asset", "definition": None, "synonyms": [], "subclass_of": None,
         "evidence": EVIDENCE},
        {"concept_id": "t:Line", "label": "line", "definition": "A phone line.", "synonyms": ["phone line"],
         "subclass_of": "t:Asset", "evidence": EVIDENCE},
    ],
    "properties": [
        {"property_id": "t:Line.status", "label": "status", "domain": "t:Line", "kind": "attribute",
         "range_kind": "enum", "range_ref": "t:LineStatus", "cardinality": "one", "required": True,
         "unit": None, "definition": None, "evidence": EVIDENCE},
    ],
    "enumerations": [
        {"enum_id": "t:LineStatus", "closed": True, "evidence": EVIDENCE, "values": [
            {"value_id": "t:LineStatus.Active", "label": "Active"},
            {"value_id": "t:LineStatus.Suspended", "label": "Suspended"},
        ]},
    ],
    "constraints": [
        {"constraint_id": "AX_L0001_01", "type": "permitted_reasons", "about": "t:LineStatus.Suspended",
         "reasons": [{"reason_id": "AX_L0001_01.R1", "text": "Overdue bill.", "uses": ["t:Line.status"],
                      "condition_ids": ["C_0003_01"]}],
         "evidence": EVIDENCE},
    ],
    "facts": [{"fact_id": "F_L0001_01", "predicate": "line_kind", "value": "phone", "datatype": "string",
               "evidence": EVIDENCE}],
    "rule_references": [{"rule_id": "R_L0003_01", "refers_to": ["t:Line", "t:Line.status", "t:LineStatus.Suspended"]}],
    "unmapped": [{"information_id": "I_L0002_01", "reason": "background only"}],
}


def test_valid_result_loads(tmp_path: Path) -> None:
    result, manifest, ontology = load_result(write_result(tmp_path / "run"))
    assert len(result.rules) == 4 and manifest.status == "completed" and ontology["namespace"] == "t"


def test_rejects_old_schema_and_broken_references(tmp_path: Path) -> None:
    run = write_result(tmp_path / "run")
    rules = json.loads((run / "atomic-rules.json").read_text())
    rules["rules"][1]["condition"] = "C_9999_01"
    (run / "atomic-rules.json").write_text(json.dumps(rules))
    with pytest.raises(InvalidResult) as caught:
        load_result(run)
    assert caught.value.errors == ["R_L0004_01: unknown conditions ['C_9999_01']"]

    information = json.loads((run / "information.json").read_text())
    information["schema_version"] = "2.1"
    (run / "information.json").write_text(json.dumps(information))
    with pytest.raises(InvalidResult, match="information.json: schema_version is '2.1'"):
        load_result(run)


def edit(path: Path, field: str, change) -> None:
    content = json.loads(path.read_text())
    change(content[field])
    path.write_text(json.dumps(content))


def test_branched_24_result_loads_and_branch_must_match(tmp_path: Path) -> None:
    run = write_result(tmp_path / "run", version="2.4")

    def add_branches(rules: list) -> None:
        rules[0]["branch"] = "yes"
        rules.append({**rule("R_L0003_02_inf", 3, "do nothing", "C_0003_01"), "branch": "no"})
        rules[-1]["action"]["modality"] = "should"

    def gate(rid: str, to: str, branch: str) -> dict:
        return {"relation_id": rid, "type": "conditional", "from": "R_L0005_01", "to": to,
                "via_condition": "C_0003_01", "branch": branch, "original_line": line(3)}

    edit(run / "atomic-rules.json", "rules", add_branches)
    edit(run / "relations.json", "relations", lambda relations: relations.extend([
        gate("E_L0003_01", "R_L0003_01", "yes"), gate("E_L0003_02", "R_L0003_02_inf", "no"),
        {"relation_id": "E_L0002_02", "type": "context", "from": "I_L0002_01", "to": "R_L0004_01",
         "original_line": line(2)},
    ]))
    result, manifest, _ = load_result(run)
    assert manifest.schema_version == "2.4" and len(result.relations) == 7

    edit(run / "relations.json", "relations", lambda relations: relations[4].update(branch="no"))
    with pytest.raises(InvalidResult) as caught:
        load_result(run)
    assert caught.value.errors == ["E_L0003_01: branch no does not match R_L0003_01"]

    edit(run / "relations.json", "relations", lambda relations: relations[4].update(branch="yes"))
    (run / "run-manifest.json").write_text((run / "run-manifest.json").read_text().replace('"2.4"', '"2.3"'))
    with pytest.raises(InvalidResult, match="run-manifest.json: schema_version is '2.3', result files are"):
        load_result(run)


def test_rejects_relation_from_wrong_information_kind(tmp_path: Path) -> None:
    run = write_result(tmp_path / "run")
    relations = json.loads((run / "relations.json").read_text())
    relations["relations"][0]["from"] = "I_L0002_01"
    (run / "relations.json").write_text(json.dumps(relations))
    with pytest.raises(InvalidResult) as caught:
        load_result(run)
    assert caught.value.errors == ["E_L0001_01: defines cannot start at context information"]


def test_rejects_invalid_ontology(tmp_path: Path) -> None:
    run = write_result(tmp_path / "run")
    ontology = json.loads((run / "ontology.json").read_text())
    ontology["rule_references"][0]["refers_to"].append("t:Missing")
    (run / "ontology.json").write_text(json.dumps(ontology))
    with pytest.raises(InvalidResult, match="t:Missing does not exist"):
        load_result(run)


def test_constraint_may_cite_a_rule_line(tmp_path: Path) -> None:
    run = write_result(tmp_path / "run")
    ontology = json.loads((run / "ontology.json").read_text())
    ontology["constraints"][0]["evidence"].append({"rule_id": "R_L0004_01", "lines": [4]})
    (run / "ontology.json").write_text(json.dumps(ontology))
    load_result(run)

    ontology["constraints"][0]["evidence"][-1]["lines"] = [3]
    (run / "ontology.json").write_text(json.dumps(ontology))
    with pytest.raises(InvalidResult, match=r"lines \[3\] not in R_L0004_01 original_line"):
        load_result(run)


def test_ontology_evidence_requires_one_resolvable_source(tmp_path: Path) -> None:
    run = write_result(tmp_path / "run")
    path = run / "ontology.json"
    ontology = json.loads(path.read_bytes())
    evidence = ontology["constraints"][0]["evidence"][0]
    evidence["rule_id"] = "R_L9999_01"
    path.write_text(json.dumps(ontology), encoding="utf-8")
    with pytest.raises(InvalidResult, match="exactly one"):
        load_result(run)

    del evidence["information_id"]
    path.write_text(json.dumps(ontology), encoding="utf-8")
    with pytest.raises(InvalidResult, match="R_L9999_01 does not exist"):
        load_result(run)


def test_refuses_existing_database(tmp_path: Path) -> None:
    (tmp_path / "graph.lbdb").write_text("")
    with pytest.raises(FileExistsError):
        build(write_result(tmp_path / "run"), tmp_path / "graph.lbdb")


@pytest.fixture
def conn(tmp_path: Path):
    lb = pytest.importorskip("ladybug")
    assert main(["build-db", str(write_result(tmp_path / "run")), str(tmp_path / "graph.lbdb")]) == 0
    db = lb.Database(str(tmp_path / "graph.lbdb"), read_only=True)
    connection = lb.Connection(db)
    yield connection
    connection.close()
    db.close()


def rows(conn, query: str, params: dict | None = None) -> list[list]:
    return [list(row) for row in conn.execute(query, params or {}).get_all()]


def test_build_loads_every_item(conn) -> None:
    assert rows(conn, "MATCH (r:Rule) RETURN count(r)") == [[4]]
    assert rows(conn, "MATCH (:Rule)-[e:PRECEDES]->(:Rule) RETURN e.type, e.relation_id") == [["sequential", "E_L0004_01"]]
    assert rows(conn, "MATCH (i:Information)-[e:INFORMS]->(r:Rule) WHERE e.type = 'results_from' "
                      "RETURN i.information_id, r.rule_id") == [["I_L0002_01", "R_L0004_01"]]
    assert rows(conn, "MATCH (r:Rule)-[:IN_GROUP]->(g:ParallelGroup) RETURN r.rule_id ORDER BY r.rule_id") == [
        ["R_L0005_01"], ["R_L0005_02"],
    ]
    assert rows(conn, "MATCH (i:Information {information_id: 'I_L0002_01'}) RETURN i.unmapped_reason") == [
        ["background only"],
    ]
    assert rows(conn, "MATCH (r:Run) RETURN r.policy, r.ontology_namespace") == [["policy.md", "t"]]
    assert rows(conn, "MATCH (q:CompetencyQuestion) RETURN q.cq_id") == [["CQ_01"]]


def test_example_rules_about_a_concept_or_its_subclasses(conn) -> None:
    query = (
        "MATCH (r:Rule)-[:REFERS_TO]->(c:Concept)-[:SUBCLASS_OF*0..10]->(:Concept {concept_id: $concept}) "
        "RETURN DISTINCT r.rule_id, r.modality, r.action, r.source_lines"
    )
    assert rows(conn, query, {"concept": "t:Asset"}) == [["R_L0003_01", "must", "ask the user to reboot", [3]]]


def test_example_rule_context(conn) -> None:
    query = (
        "MATCH (r:Rule {rule_id: $rule}) "
        "OPTIONAL MATCH (r)-[:USES_CONDITION]->(c:Condition) "
        "OPTIONAL MATCH (i:Information)-[:INFORMS]->(r) "
        "OPTIONAL MATCH (r)-[:PRECEDES]->(next:Rule) "
        "RETURN c.subject, c.operator, c.value_json, i.text, next.rule_id"
    )
    assert rows(conn, query, {"rule": "R_L0003_01"}) == [
        ["line status", "equal", '"Suspended"', "A line is an asset.", "R_L0004_01"],
    ]


def test_example_evidence_for_ontology_terms(conn) -> None:
    query = (
        "MATCH (p:Property {property_id: $property})-[e:EVIDENCED_BY]->(i:Information) "
        "RETURN i.information_id, e.source_lines, i.source_text"
    )
    assert rows(conn, query, {"property": "t:Line.status"}) == [["I_L0001_01", [1], LINES["1"]]]
