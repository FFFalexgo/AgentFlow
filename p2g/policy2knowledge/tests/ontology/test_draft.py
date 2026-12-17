"""Offline tests for Stage 4: the cold-start draft ontology build.

The data is a small synthetic development policy built here (not a real policy), run through the real profile, align
and generalize stages with no model. Nothing calls a model or a database.
"""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest
from pydantic import ValidationError

from p2g.policy2knowledge.ontology.cli import main
from p2g.policy2knowledge.ontology.draft import BuildResult, run_build, term_outcome
from p2g.policy2knowledge.ontology.induction.signatures import abstraction, descendants
from p2g.policy2knowledge.ontology.validation import check_draft
from p2g.policy2knowledge.schemas.ontology.alignment import VocabularyTerm
from p2g.policy2knowledge.schemas.ontology.ontology import (
    Constraint, ConstraintSupport, HierarchyEdge, Provenance, SourceSupport,
)

import fixture_builder as fb

GENERATED = Path(__file__).parents[2] / "schemas" / "generated" / "ontology"
FIXTURES = Path(__file__).parent / "fixtures"
LINES = {n: f"Development line {n}." for n in range(1, 21)}
DOC, PAY, REC, T4 = "ENT_L0002_01", "ENT_L0003_01", "ENT_L0004_01", "ENT_L0004_02"
ALPHA, BETA, PRIMARY, APPLICANT_T, APPLICANT, NOTICE = (
    "ENT_L0005_01", "ENT_L0005_02", "ENT_L0007_01", "ENT_L0008_01", "ENT_L0008_02", "ENT_L0009_01",
)


def ent(entity_id: str, label: str, kind: str = "type_reference", hint: str | None = None) -> dict:
    return {"entity_id": entity_id, "label": label, "kind": kind, **({"type_hint": hint} if hint else {}), "evidence": [{"line": int(entity_id[5:9])}]}


def claim(claim_id: str, subject: str, predicate: str, obj: str, claim_type: str = "definition", **extra: object) -> dict:
    return {
        "claim_id": claim_id, "subject": subject, "predicate": predicate, "object": obj, "claim_type": claim_type,
        "condition_status": "conditional" if "condition" in extra else "unconditional", "evidence": [{"line": int(claim_id[4:8])}], **extra,
    }


def info(number: int, *claims: dict) -> dict:
    return {"information_id": f"I_L{number:04d}_01", "kind": "definition", "text": LINES[number], "original_line": {str(number): LINES[number]}, "claims": list(claims)}


def rule(rule_id: str, modality: str, predicate: str, participants: list[dict], condition: str | None = None, negated: bool = False) -> dict:
    line = int(rule_id[3:7])
    return {
        "rule_id": rule_id, "original_line": {str(line): LINES[line]}, "condition": condition, **({"branch": "yes"} if condition else {}),
        "action": {"actor": "agent", "modality": modality, "do": f"{predicate} it"},
        "event": {"predicate": predicate, "negated": negated, "participants": participants},
    }


def run_files(policy_id: str) -> dict[str, dict]:
    a = fb.attr
    entities = [
        ent(DOC, "Document"), ent(PAY, "Paystub", hint="Document"), ent(REC, "Record"), ent(T4, "T4"), ent(ALPHA, "Alpha"),
        ent(BETA, "Beta"), ent(PRIMARY, "primary document", "role", "Document"), ent(APPLICANT_T, "Applicant"),
        ent(APPLICANT, "applicant 1", "instance", "Applicant"), ent(NOTICE, "Notice"),
    ]
    conditions = [
        {"condition_id": "C_0009_01", "subject": "has notice", "operator": "equal", "value": True,
         "subject_ref": a(APPLICANT, "hasNotice"), "typed_value": {"kind": "boolean", "value": True}},
        {"condition_id": "C_0010_01", "subject": "paystub age", "operator": "greater_than", "value": 90,
         "subject_ref": a(PAY, "ageDays"), "typed_value": {"kind": "quantity", "value": 90, "unit": "days"}},
        {"condition_id": "C_0011_01", "subject": "income source", "operator": "equal", "value": "single",
         "subject_ref": a(APPLICANT, "sourceCount"), "typed_value": {"kind": "enumeration", "value": "single"}},
    ]
    information = [
        info(3, claim("CL_L0003_01", PAY, "isA", DOC)),
        info(4, claim("CL_L0004_01", PAY, "isA", REC), claim("CL_L0004_02", T4, "isKindOf", DOC, "assertion")),
        info(5, claim("CL_L0005_01", ALPHA, "isA", BETA)),
        info(6, claim("CL_L0006_01", BETA, "isA", ALPHA)),
        info(7, claim("CL_L0007_01", PRIMARY, "isA", DOC)),
        info(8, claim("CL_L0008_01", APPLICANT, "isA", APPLICANT_T)),
        info(9, claim("CL_L0009_01", NOTICE, "isA", DOC, condition="C_0009_01")),
    ]
    rules = [
        rule("R_L0010_01", "must_not", "accept", [{"role": "object", "target": PAY}], "C_0010_01", negated=True),
        rule("R_L0011_01", "must", "verify", [{"role": "object", "target": PAY}], "C_0011_01"),
        rule("R_L0012_01", "may", "accept", [{"role": "object", "target": PAY}, {"role": "document_role", "target": PRIMARY}]),
        rule("R_L0013_01", "must", "verify", [{"role": "object", "target": T4}]),
    ]
    return {
        "atomic-rules": {"rules": rules}, "conditions": {"conditions": conditions}, "information": {"information": information},
        "issues": {"issues": []}, "relations": {"relations": []}, "entities": {"entities": entities},
        "bundles": {"scopes": [], "bundles": []}, "run-manifest": fb.manifest(policy_id, len(LINES)),
    }


def runs(tmp_path: Path, policies: tuple[str, ...] = ("dev-policy-e",)) -> list[str]:
    paths = []
    for policy in policies:
        path = tmp_path / f"run-{policy}"
        if not path.exists():
            fb.write_run(path, run_files(policy))
        paths.append(str(path))
    return paths


def build(tmp_path: Path, policies: tuple[str, ...] = ("dev-policy-e",), name: str = "build", **options) -> BuildResult:
    return run_build(runs(tmp_path, policies), tmp_path / name, ["test"], **options)


def edges(result: BuildResult) -> dict[tuple[str, str, str], HierarchyEdge]:
    return {(e.relation, e.child, e.parent): e for e in result.draft.hierarchy}


def review(result: BuildResult, element_kind: str | None = None) -> dict:
    return {r.element_id: r for r in result.review.entries if element_kind in (None, r.element_kind)}


T = "term:type:"


def test_explicit_subtypes_and_multiple_parents_are_accepted(tmp_path: Path) -> None:
    result = build(tmp_path)
    found = edges(result)
    to_document, to_record = found["subclass_of", T + "paystub", T + "document"], found["subclass_of", T + "paystub", T + "record"]
    assert to_document.status == to_record.status == "accepted"
    assert "explicit_definition" in to_document.reasons and set(to_document.provenance.basis) == {"explicit_claim", "type_hint"}
    assert {s.at.record_id for s in to_document.provenance.sources} >= {"CL_L0003_01", PAY}
    assert found["subclass_of", T + "t4", T + "document"].reasons == ["explicit_statement"]  # an unconditional assertion
    assert result.validation.status == "valid"
    paystub = next(c for c in result.draft.concepts if c.concept_id == T + "paystub")
    assert paystub.definition == LINES[3] and paystub.definition_source.record_id == "CL_L0003_01"
    # the structural relation is hierarchy evidence: its claims map to the edge, not to a domain predicate
    assert not any(p.predicate_id == "term:relation:isa" for p in result.draft.predicates)
    assert review(result, "predicate")["term:relation:isa"].outcome == "rejected"
    mapped = {m.at.record_id: m.target for m in result.alignments.mappings if m.candidate_id == "relation:isa"}
    assert mapped["CL_L0004_01"].element_kind == "hierarchy_edge" and mapped["CL_L0004_01"].element_id == to_record.edge_id


def test_a_cycle_is_deferred_with_its_evidence_never_silently_broken(tmp_path: Path) -> None:
    result = build(tmp_path)
    cycle = {f"edge:subclass_of:{T}alpha->{T}beta", f"edge:subclass_of:{T}beta->{T}alpha"}
    assert not cycle & {e.edge_id for e in result.draft.hierarchy}
    entries = review(result, "hierarchy_edge")
    assert all(entries[e].outcome == "deferred" and entries[e].reasons == ["cycle"] and entries[e].sources for e in cycle)
    assert {c.status for c in result.validation.checks if c.name == "acyclic"} == {"pass"}
    tampered = copy.deepcopy(result.draft)
    back = next(e for e in tampered.hierarchy if e.edge_id.endswith(f"{T}paystub->{T}document"))
    tampered.hierarchy.append(back.model_copy(update={"edge_id": "edge:back", "child": T + "document", "parent": T + "paystub"}))
    assert any(c.name == "acyclic" and c.status == "fail" for c in check_draft(tampered).checks)


def test_a_role_is_never_mistaken_for_a_class(tmp_path: Path) -> None:
    result = build(tmp_path)
    role = "term:role:primary_document"
    assert not any(e.relation == "subclass_of" and role in (e.child, e.parent) for e in result.draft.hierarchy)
    role_of = edges(result)["role_of", role, T + "document"]
    assert role_of.status == "accepted" and {"stage2_decision", "type_hint"} <= set(role_of.provenance.basis)
    rejected = review(result, "hierarchy_edge")["dev-policy-e-v1:CL_L0007_01"]
    assert rejected.outcome == "rejected" and rejected.reasons == ["role_is_not_a_kind"]
    assert next(c for c in result.draft.concepts if c.concept_id == role).kind == "role"


def test_instances_and_conditional_statements_stay_out_of_the_hierarchy(tmp_path: Path) -> None:
    result = build(tmp_path)
    entries = review(result, "hierarchy_edge")
    assert entries["dev-policy-e-v1:CL_L0008_01"].reasons == ["instance_belongs_to_kg"]
    notice = entries[f"edge:subclass_of:{T}notice->{T}document"]
    assert notice.outcome == "deferred" and notice.reasons == ["conditional_statement"]
    assert ("subclass_of", T + "notice", T + "document") not in edges(result)
    assert not any(e.child.startswith("entity:") for e in result.draft.hierarchy)


def test_a_local_threshold_stays_a_local_constraint(tmp_path: Path) -> None:
    result = build(tmp_path)
    age = "term:property:paystub.agedays"
    local = [c for c in result.draft.constraints if c.about == age]
    assert len(local) == 1 and local[0].level == "local_policy_constraint" and local[0].kind == "threshold"
    assert local[0].scope.record_id == "R_L0010_01" and local[0].value.value == 90 and local[0].operator == "greater_than"
    prop = next(p for p in result.draft.properties if p.property_id == age)
    assert [(d.datatype, d.unit) for d in prop.datatypes] == [("quantity", "days")]
    assert "90" not in prop.model_dump_json()  # the threshold is not a property of the ontology term
    assert not any(c.level == "ontology_axiom" for c in result.draft.constraints)


def test_observed_values_are_an_open_enumeration(tmp_path: Path) -> None:
    result = build(tmp_path)
    enum = next(e for e in result.draft.enumerations if e.property_id == "term:property:applicant.sourcecount")
    assert not enum.closed and [v.label for v in enum.observed_values] == ["single"] and enum.status == "proposed"
    assert "open_enumeration" in enum.reasons
    with pytest.raises(ValidationError, match="only a reviewed seed"):
        enum.model_validate({**enum.model_dump(mode="json"), "closed": True})


def test_full_support_never_becomes_a_universal_constraint(tmp_path: Path) -> None:
    result = build(tmp_path)
    full = [c for c in result.draft.constraints if c.kind == "endpoint_type" and c.support.support == c.support.eligible]
    assert full and all(c.level == "observed_pattern" and c.status == "proposed" for c in full)
    verify = next(c for c in result.draft.constraints if c.constraint_id.endswith("verify:object:" + T + "paystub"))
    assert (verify.support.support, verify.support.eligible, verify.support.missing) == (1, 2, 0)
    assert [x.record_id for x in verify.support.counterexamples] == ["R_L0013_01"]  # the rare case is kept
    base = verify.model_dump(mode="json")
    with pytest.raises(ValidationError, match="never sampled usage"):
        Constraint.model_validate({**base, "level": "ontology_axiom"})
    with pytest.raises(ValidationError, match="cannot exceed"):
        ConstraintSupport(support=2, eligible=2, missing=1, documents=1)
    promoted = copy.deepcopy(result.draft)
    promoted.constraints[0] = promoted.constraints[0].model_copy(update={"status": "accepted"})
    assert any(c.name == "evidence_and_constraints" and c.status == "fail" for c in check_draft(promoted).checks)


def test_missing_or_unresolvable_evidence_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="source occurrence or a declared seed"):
        Provenance(basis=["source_occurrence"])
    result = build(tmp_path)
    tampered = copy.deepcopy(result.draft)
    edge = tampered.hierarchy[0]
    edge.provenance.sources = [SourceSupport(at=edge.provenance.sources[0].at.model_copy(update={"record_id": "CL_L0099_01"}), evidence=edge.provenance.sources[0].evidence)]
    report = check_draft(tampered, result.alignments, result.review, profiles=_profiles(tmp_path))
    assert any(c.name == "source_paths" and c.status == "fail" and "CL_L0099_01" in c.problems[0] for c in report.checks)
    orphan = copy.deepcopy(result.draft)
    orphan.concepts = [c for c in orphan.concepts if c.concept_id != T + "record"]
    assert any(c.name == "references" and c.status == "fail" for c in check_draft(orphan).checks)


def _profiles(tmp_path: Path):
    from p2g.policy2knowledge.ontology.persistence import read_profiles

    return read_profiles(tmp_path / "build" / "profile" / "profiles.json")


def test_signature_abstraction_uses_accepted_edges_and_refuses_too_broad_supertypes(tmp_path: Path) -> None:
    result = build(tmp_path)
    verify = next(p for p in result.draft.predicates if p.predicate_id == "term:event_type:verify")
    obj = next(a for a in verify.arguments if a.name == "object")
    assert {t.label for t in obj.observed_types} == {T + "paystub", T + "t4"}
    assert (obj.abstraction, obj.abstraction_status) == (T + "document", "proposed")
    up = {"p": {"p", "doc"}, "t": {"t", "doc"}, "lease": {"lease", "doc"}, "doc": {"doc"}}
    assert abstraction({"p", "t"}, up, descendants(up)) == (None, "deferred", ["supertype_too_broad"])
    assert abstraction({"p", "x"}, up, descendants(up)) == (None, "deferred", ["no_common_supertype"])
    # a proposed (unverified) edge is never the support of an abstraction
    proposed = {k: v for k, v in up.items() if k != "lease"}
    assert abstraction({"p", "t"}, proposed, descendants(proposed))[0] == "doc"
    # a subtype of an observed type does not make the supertype too broad
    deeper = {**proposed, "digital": {"digital", "p", "doc"}}
    assert abstraction({"p", "t"}, deeper, descendants(deeper))[:2] == ("doc", "proposed")


def test_weak_evidence_never_accepts_an_edge_or_a_term(tmp_path: Path) -> None:
    files = run_files("dev-policy-e")
    t4 = next(c for i in files["information"]["information"] for c in i["claims"] if c["claim_id"] == "CL_L0004_02")
    t4["evidence"] = [{"line": 4, "mention": "not on the line", "unresolved": True}]
    fb.write_run(tmp_path / "run-dev-policy-e", files)
    result = build(tmp_path)
    edge = edges(result)["subclass_of", T + "t4", T + "document"]
    assert edge.status == "proposed" and edge.reasons == ["explicit_statement", "weak_evidence"]
    assert result.validation.status == "valid"
    excluded = SimpleNamespace(promotable=False)
    snapshot = SimpleNamespace(candidates={}, member_candidates=lambda _: [SimpleNamespace(observations=[excluded])])
    merged = VocabularyTerm(
        term_id="term:relation:needs", kind="relation", label="needs", origin="induced", disposition="merged", review="needs_review",
        members=["relation:needs", "relation:requires"], occurrences=2, promotable_occurrences=0,
    )
    assert term_outcome(snapshot, merged).outcome == "deferred"  # only unresolved claims support it


def test_seed_terms_absent_from_the_documents_keep_their_seed_provenance(tmp_path: Path) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({
        "artifact": "ontology-seed", "format_version": "ontology-seed/1.0", "seed_id": "dev-seed", "seed_version": "1", "terms": [
            {"term_id": "seed:document", "kind": "type", "label": "Document", "explicit_ids": ["type:document"], "broader": ["seed:artifact"]},
            {"term_id": "seed:artifact", "kind": "type", "label": "Artifact"},
        ]}))
    result = build(tmp_path, seed=seed)
    artifact = next(c for c in result.draft.concepts if c.concept_id == "seed:artifact")
    assert artifact.status == "accepted" and artifact.provenance.sources == [] and artifact.provenance.seed.seed_version == "1"
    seeded = edges(result)["subclass_of", "seed:document", "seed:artifact"]
    assert seeded.status == "accepted" and seeded.provenance.seed and seeded.reasons == ["seed"]
    assert edges(result)["subclass_of", T + "paystub", "seed:document"].status == "accepted"
    assert result.draft.revision == "draft:dev-seed@1" and result.validation.status == "valid"
    assert result.manifest.seed.seed_id == "dev-seed"


def test_input_order_workers_and_a_neighboring_legacy_ontology_do_not_change_the_draft(tmp_path: Path) -> None:
    policies = ("dev-policy-e", "dev-policy-f")
    reference = build(tmp_path, policies, "serial")
    inputs = runs(tmp_path, policies)
    (Path(inputs[0]) / "ontology.json").write_text('{"version": "0.1", "terms": [{"id": "Paystub", "broader": "Anything"}]}')
    for name, order, workers in (("reversed", inputs[::-1], 1), ("parallel", inputs, 4)):
        other = run_build(order, tmp_path / name, ["test"], workers=workers)
        assert other.draft.model_dump() == reference.draft.model_dump()
        assert other.alignments.model_dump() == reference.alignments.model_dump()
        assert other.review.model_dump() == reference.review.model_dump()
    accept = next(p for p in reference.draft.predicates if p.predicate_id == "term:event_type:accept")
    assert {s.documents for s in accept.signatures} == {2}


def test_a_failed_build_leaves_nothing_and_never_overwrites(tmp_path: Path) -> None:
    legacy = fb.write_run(tmp_path / "legacy", fb.legacy(run_files("dev-policy-e")))
    with pytest.raises(ValueError, match="schema_version 2.4"):
        run_build([str(legacy)], tmp_path / "out", ["test"])
    assert not (tmp_path / "out").exists()
    build(tmp_path)
    with pytest.raises(FileExistsError):
        build(tmp_path)
    with pytest.raises(SystemExit):
        main(["build", "--input", str(legacy), "--out", str(tmp_path / "x")])  # --offline or --model is required


def test_counts_report_every_outcome_with_its_reasons(tmp_path: Path) -> None:
    result = build(tmp_path)
    counts = result.manifest.counts
    entries = result.review.entries
    assert sum(counts[f"outcome:{o}"] for o in ("accepted", "proposed", "deferred", "rejected") if f"outcome:{o}" in counts) == len(entries)
    assert counts["reason:deferred:cycle"] == 2 and counts["reason:rejected:role_is_not_a_kind"] == 1
    assert counts["reason:rejected:instance_belongs_to_kg"] == 1 and counts["reason:deferred:conditional_statement"] == 1
    assert counts["draft:hierarchy"] == len(result.draft.hierarchy) and counts["validation_failed_checks"] == 0
    assert result.manifest.structural_predicates == "structural-predicates/1"


def test_cli_builds_the_committed_example_and_artifacts_match_the_exported_schemas(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    out = tmp_path / "build"
    arguments = ["build", "--input", str(FIXTURES / "dev-policy-a"), "--input", str(FIXTURES / "dev-policy-b"), "--out", str(out), "--offline"]
    assert main(arguments) == 0
    assert "a draft, not a release" in capsys.readouterr().out
    assert sorted(p.name for p in out.iterdir()) == [
        "align", "alignments.json", "generalize", "manifest.json", "ontology-draft.json", "profile", "review.json", "validation.json",
    ]
    for name, schema in (
        ("ontology-draft.json", "ontology-draft"), ("alignments.json", "draft-alignments"), ("review.json", "draft-review"),
        ("validation.json", "validation"), ("manifest.json", "draft-manifest"),
    ):
        document = json.loads((out / name).read_text())
        jsonschema.Draft202012Validator(json.loads((GENERATED / f"{schema}.schema.json").read_text())).validate(document)
        assert ": null" not in (out / name).read_text()
    draft = json.loads((out / "ontology-draft.json").read_text())
    assert draft["status"] == "draft" and draft["format_version"] == "ontology-draft/1.0"
    subtype = next(e for e in draft["hierarchy"] if e["child"] == T + "paystub" and e["parent"] == T + "document")
    assert subtype["relation"] == "subclass_of" and subtype["status"] == "accepted"
    accept = next(p for p in draft["predicates"] if p["predicate_id"] == "term:event_type:accept")
    obj = next(c for c in draft["constraints"] if c["constraint_id"] == f"constraint:endpoint:term:event_type:accept:object:{T}paystub")
    assert obj["support"] == {"support": 4, "eligible": 4, "missing": 0, "documents": 2, "counterexamples": []} and obj["level"] == "observed_pattern"
    assert {a["name"] for a in accept["arguments"]} == {"object", "document_role"}
    assert main(["validate", str(out)]) == 0 and main(["validate", str(out / "ontology-draft.json")]) == 0
    assert main(arguments) == 1  # never overwrites
    draft["hierarchy"][0]["parent"] = "term:type:nowhere"
    (tmp_path / "broken.json").write_text(json.dumps(draft))
    assert main(["validate", str(tmp_path / "broken.json")]) == 1
