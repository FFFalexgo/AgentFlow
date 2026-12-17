"""Offline tests for Stage 3: typed structural generalization.

All data is a small synthetic development policy built here (not a real policy). Runs go through the real profile and
align stages with no model, then through `run_generalize`. Nothing calls a model.
"""

import copy
import json
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from p2g.policy2knowledge.ontology.align import run_align
from p2g.policy2knowledge.ontology.cli import main
from p2g.policy2knowledge.ontology.generalize import GeneralizeResult, run_generalize
from p2g.policy2knowledge.ontology.induction.antiunify import round_trip
from p2g.policy2knowledge.ontology.induction.structures import StructureBuilder, build_lookup
from p2g.policy2knowledge.ontology.persistence import load_input, read_artifact
from p2g.policy2knowledge.ontology.pipeline import run_profile
from p2g.policy2knowledge.ontology.validation import check_patterns
from p2g.policy2knowledge.schemas.ontology.patterns import Cond, PatternsFile

import fixture_builder as fb


GENERATED = Path(__file__).parents[2] / "schemas" / "generated" / "ontology"
LINES = {n: f"Development line {n}." for n in range(1, 21)}


def ent(entity_id: str, label: str, kind: str = "instance", hint: str | None = None, **extra: object) -> dict:
    line = int(entity_id[5:9])
    return {"entity_id": entity_id, "label": label, "kind": kind, **({"type_hint": hint} if hint else {}), "evidence": [{"line": line}], **extra}


def claim(claim_id: str, subject: object, predicate: str, obj: object | None, **extra: object) -> dict:
    status = "conditional" if "condition" in extra else "unconditional"
    return {
        "claim_id": claim_id, "subject": subject, "predicate": predicate, **({"object": obj} if obj else {}),
        "condition_status": extra.pop("condition_status", status), "evidence": [{"line": int(claim_id[4:8])}], **extra,
    }


def info(number: int, **records: list) -> dict:
    return {"information_id": f"I_L{number:04d}_01", "kind": "definition", "text": LINES[number], "original_line": {str(number): LINES[number]}, **records}


def rule(rule_id: str, modality: str, predicate: str, target: str, condition: object = None, branch: str | None = None) -> dict:
    line = int(rule_id[3:7])
    return {
        "rule_id": rule_id, "original_line": {str(line): LINES[line]}, "condition": condition, **({"branch": branch} if branch else {}),
        "action": {"actor": "agent", "modality": modality, "do": f"{predicate} it"},
        "event": {"predicate": predicate, "participants": [{"role": "object", "target": target}]},
    }


def run_files(policy_id: str = "dev-policy-c") -> dict[str, dict]:
    a = fb.attr
    entities = [
        ent("ENT_L0002_01", "Option 1", hint="Option"), ent("ENT_L0002_02", "Paystub", "type_reference", "Document"),
        ent("ENT_L0003_01", "Option 2", hint="Option"), ent("ENT_L0003_02", "Notice of Assessment", "type_reference", "Document", aliases=["NOA"]),
        ent("ENT_L0004_01", "paystub A", hint="Document"), ent("ENT_L0004_02", "noa A", hint="Document"),
        ent("ENT_L0005_01", "t4 B", hint="Document"), ent("ENT_L0005_02", "noa B", hint="Document"),
        ent("ENT_L0006_01", "employee 1", hint="Employee"), ent("ENT_L0007_01", "employee 2", hint="Employee"),
        ent("ENT_L0008_01", "employee 3", hint="Employee"),
        ent("ENT_L0010_01", "document X", hint="Document"), ent("ENT_L0011_01", "document Y", hint="Document"),
        ent("ENT_L0014_01", "Option 3", hint="Option"), ent("ENT_L0014_02", "Option 4", hint="Option"),
        ent("ENT_L0015_01", "Option 5", hint="Option"), ent("ENT_L0015_02", "Option 6", hint="Option"),
        ent("ENT_L0016_01", "gold accounts", "type_reference"),
    ]
    conditions = [
        {"condition_id": "C_0003_01", "subject": "income source", "operator": "equal", "value": "single",
         "subject_ref": a("ENT_L0003_01", "sourceCount"), "typed_value": {"kind": "enumeration", "value": "single"}},
        {"condition_id": "C_0008_01", "subject": "exempt", "operator": "equal", "value": True,
         "subject_ref": a("ENT_L0008_01", "isExempt"), "typed_value": {"kind": "boolean", "value": True}},
        {"condition_id": "C_0012_01", "subject": "single income", "operator": "equal", "value": True,
         "subject_ref": a("ENT_L0006_01", "single"), "typed_value": {"kind": "boolean", "value": True}},
    ]
    paystub, noa = "ENT_L0002_02", "ENT_L0003_02"
    rules = [
        rule("R_L0009_01", "must", "verify", paystub),
        rule("R_L0009_02", "may", "verify", paystub),
        rule("R_L0012_01", "must", "verify", paystub, "C_0012_01", "yes"),
        rule("R_L0012_02", "must", "verify", paystub, "C_0012_01", "no"),
        {"rule_id": "R_L0013_01_inf", "original_line": {"13": LINES[13]}, "condition": "C_0012_01", "branch": "no",
         "action": {"actor": "agent", "modality": "should", "do": "do nothing"}},
    ]
    information = [
        info(2, claims=[claim("CL_L0002_01", "ENT_L0002_01", "acceptsDocument", paystub)]),
        info(3, claims=[claim("CL_L0003_01", "ENT_L0003_01", "acceptsDocument", noa, condition="C_0003_01")]),
        info(4, claims=[claim("CL_L0004_01", a("ENT_L0004_01", "income"), "matchesIncome", a("ENT_L0004_02", "income"))]),
        info(5, claims=[claim("CL_L0005_01", a("ENT_L0005_01", "income"), "matchesIncome", a("ENT_L0005_02", "income"))]),
        info(10, claims=[claim("CL_L0010_01", a("ENT_L0010_01", "income"), "selfConsistent", a("ENT_L0010_01", "income"))]),
        info(11, claims=[claim("CL_L0011_01", a("ENT_L0011_01", "income"), "selfConsistent", a("ENT_L0011_01", "income"))]),
        info(14, claims=[claim("CL_L0014_01", "ENT_L0014_01", "allowsDocument", paystub), claim("CL_L0014_02", "ENT_L0014_02", "allowsDocument", noa)]),
        info(15, claims=[claim("CL_L0015_01", "ENT_L0015_01", "allowsDocument", paystub), claim("CL_L0015_02", "ENT_L0015_02", "allowsDocument", noa)]),
        info(16, claims=[claim("CL_L0016_01", "ENT_L0016_01", "mayHaveFee", None, condition_status="unresolved")]),
    ]
    for number, employee, expression in (
        (6, "ENT_L0006_01", {"operator": "multiply", "operands": [a("ENT_L0006_01", "rate"), a("ENT_L0006_01", "hours")]}),
        (7, "ENT_L0007_01", {"operator": "multiply", "operands": [a("ENT_L0007_01", "rate"), a("ENT_L0007_01", "hours")]}),
        (8, "ENT_L0008_01", {"operator": "identity", "operands": [a("ENT_L0008_01", "rate")]}),
    ):
        refs = [o for o in expression["operands"]]
        information.append(info(number, calculations=[{
            "calculation_id": f"CA_L{number:04d}_01", "output": a(employee, "pay"), "inputs": refs, "expression": expression,
            "unit": "CAD", "evidence": [{"line": number}], **({"condition": "C_0008_01"} if number == 8 else {}),
        }]))
    return {
        "atomic-rules": {"rules": rules}, "conditions": {"conditions": conditions}, "information": {"information": information},
        "issues": {"issues": [{
            "issue_id": "Q_L0016_01", "kind": "ambiguity", "description": "Which accounts carry the fee is not stated.",
            "item_ids": ["CL_L0016_01"], "original_line": {"16": LINES[16]}}]},
        "relations": {"relations": []}, "entities": {"entities": entities},
        "bundles": {"scopes": [], "bundles": [
            {"bundle_id": "B_L0014_01", "kind": "alternatives", "operator": "any", "members": ["CL_L0014_01", "CL_L0014_02"], "evidence": [{"line": 14}]},
            {"bundle_id": "B_L0015_01", "kind": "alternatives", "operator": "exactly_one", "members": ["CL_L0015_01", "CL_L0015_02"], "evidence": [{"line": 15}]},
        ]},
        "run-manifest": fb.manifest(policy_id, len(LINES)),
    }


def pipeline(tmp_path: Path, policies: tuple[str, ...] = ("dev-policy-c",)) -> tuple[list[str], Path, Path]:
    inputs = [str(fb.write_run(tmp_path / f"run-{policy}", run_files(policy))) for policy in policies]
    run_profile(inputs, tmp_path / "profiles", ["test"])
    run_align(tmp_path / "profiles" / "profiles.json", tmp_path / "align", ["test"])
    return inputs, tmp_path / "profiles" / "profiles.json", tmp_path / "align"


def generalize(tmp_path: Path, policies: tuple[str, ...] = ("dev-policy-c",), name: str = "patterns", **options) -> GeneralizeResult:
    if (tmp_path / "profiles").exists():
        inputs = [str(tmp_path / f"run-{p}") for p in policies]
        profiles, align = tmp_path / "profiles" / "profiles.json", tmp_path / "align"
    else:
        inputs, profiles, align = pipeline(tmp_path, policies)
    return run_generalize(inputs, profiles, align, tmp_path / name, ["test"], **options)


def by_record(result: GeneralizeResult) -> dict:
    return {(o.at.input_id, o.at.record_id): p for p in result.patterns.patterns for o in p.occurrences}


def abstentions(result: GeneralizeResult, code: str) -> dict:
    return {a.at.record_id: a for a in result.patterns.abstentions if a.code == code}


def test_two_options_accept_different_documents_with_one_shared_pattern(tmp_path: Path) -> None:
    result = generalize(tmp_path)
    pattern = by_record(result)["dev-policy-c-v1", "CL_L0002_01"]
    assert by_record(result)["dev-policy-c-v1", "CL_L0003_01"] is pattern
    assert [o.at.record_id for o in pattern.occurrences] == ["CL_L0002_01", "CL_L0003_01"] and pattern.support.occurrences == 2
    # the option and the document are two typed variables; no option/document combination is enumerated
    assert [(v.form, v.entity_kind) for v in pattern.variables] == [("entity", "instance"), ("entity", "type_reference")]
    assert all(v.sort and v.requirement is None for v in pattern.variables)
    assert len(pattern.occurrences) == 2 and all(len(o.substitution) == 2 for o in pattern.occurrences)


def test_the_single_income_restriction_stays_local_to_the_noa_use(tmp_path: Path) -> None:
    pattern = by_record(generalize(tmp_path))["dev-policy-c-v1", "CL_L0002_01"]
    paystub_use, noa_use = pattern.occurrences
    assert paystub_use.guard.condition is None and paystub_use.guard.conditions == []
    assert noa_use.guard.condition == Cond(op="leaf", condition_id="C_0003_01")
    assert [c.condition_id for c in noa_use.guard.conditions] == ["C_0003_01"]
    assert "C_0003_01" not in json.dumps(pattern.body.model_dump(mode="json"))
    assert noa_use.guard.context.condition_status == "conditional" and paystub_use.guard.context.condition_status == "unconditional"


def test_two_documents_compared_stay_two_variables(tmp_path: Path) -> None:
    result = generalize(tmp_path)
    different = by_record(result)["dev-policy-c-v1", "CL_L0004_01"]
    assert len(different.variables) == 2 and different.body.args[0].owner.name != different.body.args[1].owner.name
    assert [v.sort for v in different.variables] == [different.variables[0].sort] * 2
    same = by_record(result)["dev-policy-c-v1", "CL_L0010_01"]
    assert len(same.variables) == 1 and same.body.args[0].owner == same.body.args[1].owner
    for occurrence in same.occurrences:
        assert occurrence.original.args[0].owner == occurrence.original.args[1].owner


def test_rate_times_hours_stays_apart_from_the_exception_that_ignores_hours(tmp_path: Path) -> None:
    result = generalize(tmp_path)
    pattern = by_record(result)["dev-policy-c-v1", "CA_L0006_01"]
    assert {o.at.record_id for o in pattern.occurrences} == {"CA_L0006_01", "CA_L0007_01"} and len(pattern.variables) == 1
    assert ("dev-policy-c-v1", "CA_L0008_01") not in by_record(result)
    split = abstentions(result, "incompatible_structure")["CA_L0008_01"]
    assert split.against and split.against.record_id == "CA_L0006_01" and "expr:" in (split.path or "")
    assert "CA_L0008_01" in abstentions(result, "one_off")


def test_modality_and_branch_polarity_are_never_unified(tmp_path: Path) -> None:
    result = generalize(tmp_path)
    together = by_record(result)
    must = together["dev-policy-c-v1", "R_L0009_01"]
    assert together["dev-policy-c-v1", "R_L0012_01"] is must and not must.variables
    modality = abstentions(result, "fixed_mismatch")
    assert modality["R_L0009_02"].path.endswith("/modality") and "may" in modality["R_L0009_02"].message and "must" in modality["R_L0009_02"].message
    assert modality["R_L0012_02"].path.endswith("/polarity")
    assert ("dev-policy-c-v1", "R_L0012_02") not in together and ("dev-policy-c-v1", "R_L0009_02") not in together
    # an optional guard on one occurrence does not become a guard of the pattern, and does not vanish
    guards = {o.at.record_id: o.guard for o in must.occurrences}
    assert guards["R_L0009_01"].condition is None and guards["R_L0012_01"].condition is not None
    assert guards["R_L0012_01"].context.branch == "yes"


def test_at_least_one_and_exactly_one_alternatives_are_not_unified(tmp_path: Path) -> None:
    result = generalize(tmp_path)
    together = by_record(result)
    any_pattern, one_pattern = together["dev-policy-c-v1", "CL_L0014_01"], together["dev-policy-c-v1", "CL_L0015_01"]
    assert any_pattern is not one_pattern
    assert together["dev-policy-c-v1", "CL_L0014_02"] is any_pattern and together["dev-policy-c-v1", "CL_L0015_02"] is one_pattern
    mismatch = abstentions(result, "alternation_mismatch")["CL_L0015_01"]
    assert mismatch.against and mismatch.against.record_id == "CL_L0014_01"
    assert [b.operator for o in one_pattern.occurrences for b in o.guard.context.bundles] == ["exactly_one"] * 2


def test_unresolved_claims_inferred_rules_and_one_offs_are_not_generalized(tmp_path: Path) -> None:
    result = generalize(tmp_path)
    assert "CL_L0016_01" in abstentions(result, "unresolved_claim_excluded")
    assert not any(o.at.record_id.endswith("_inf") for p in result.patterns.patterns for o in p.occurrences)
    assert all(p.support.occurrences >= 2 and p.generalized for p in result.patterns.patterns)
    counts = result.manifest.counts
    assert counts["structures"] == counts["occurrences_in_generalized_patterns"] + len(abstentions(result, "one_off"))


def test_support_is_counted_per_document_and_local_ids_collide_safely(tmp_path: Path) -> None:
    result = generalize(tmp_path, ("dev-policy-c", "dev-policy-d"))
    pattern = by_record(result)["dev-policy-c-v1", "CA_L0006_01"]
    assert pattern.support.documents == 2 and pattern.support.occurrences == 4
    assert {(c.label, c.count) for c in pattern.support.per_document} == {("dev-policy-c-v1", 2), ("dev-policy-d-v1", 2)}
    assert len({(o.at.input_id, o.at.record_id) for o in pattern.occurrences}) == 4
    assert len(pattern.variables) == 1 and len(pattern.variables[0].name) > 0
    bindings = {b.term.ident for o in pattern.occurrences for b in o.substitution}
    assert len(bindings) == 4  # the same local entity ID in two documents is two entities


def test_concepts_are_constants_across_documents_and_instances_are_variables(tmp_path: Path) -> None:
    pattern = by_record(generalize(tmp_path, ("dev-policy-c", "dev-policy-d")))["dev-policy-c-v1", "R_L0009_01"]
    assert not pattern.variables and pattern.support.documents == 2
    assert pattern.body.args[5].args[0].ident.startswith("concept:")


def test_input_order_and_workers_do_not_change_the_result(tmp_path: Path) -> None:
    inputs, profiles, align = pipeline(tmp_path, ("dev-policy-c", "dev-policy-d"))

    def stable(name: str, order: list[str], **options) -> dict:
        result = run_generalize(order, profiles, align, tmp_path / name, ["test"], **options)
        return {"patterns": result.patterns.model_dump(mode="json"), "counts": result.manifest.counts}

    reference = stable("serial", inputs)
    assert stable("reversed", inputs[::-1]) == reference
    assert stable("parallel", inputs, workers=4) == reference
    assert reference["patterns"]["patterns"]


def test_bypass_keeps_every_structure_as_its_own_pattern(tmp_path: Path) -> None:
    on = generalize(tmp_path)
    off = generalize(tmp_path, name="off", enabled=False)
    assert off.patterns.mode == "none" and not any(p.generalized or p.variables for p in off.patterns.patterns)
    assert len(off.patterns.patterns) == on.manifest.counts["structures"]
    assert {a.code for a in off.patterns.abstentions} == {"unresolved_claim_excluded"}
    assert check_patterns(off.patterns) == []


def test_round_trip_restores_every_occurrence_and_detects_tampering(tmp_path: Path) -> None:
    result = generalize(tmp_path, ("dev-policy-c", "dev-policy-d"))
    assert check_patterns(result.patterns) == []
    pattern = copy.deepcopy(by_record(result)["dev-policy-c-v1", "CA_L0006_01"])
    loaded = load_input(str(tmp_path / "run-dev-policy-c"))
    lookup = build_lookup(read_artifact(tmp_path / "align" / "alignment.json"), read_artifact(tmp_path / "align" / "vocabulary.json"))
    fresh = {(s.at.input_id, s.at.record_id): s for s in StructureBuilder(loaded, lookup).build()[0]}
    pattern.occurrences = [o for o in pattern.occurrences if o.at.input_id == loaded.input_id]
    assert round_trip(pattern, fresh) is None
    tampered = copy.deepcopy(pattern)
    tampered.occurrences[1].substitution[0].term = tampered.occurrences[0].substitution[0].term
    path, message = round_trip(tampered, fresh)
    assert path.startswith("/calc:computed") and "entity" in message
    tampered = copy.deepcopy(pattern)
    tampered.occurrences[1].guard = tampered.occurrences[0].guard.model_copy(update={"condition": Cond(op="leaf", condition_id="C_0008_01")})
    assert round_trip(tampered, fresh)[0] == "guard"
    broken = copy.deepcopy(result.patterns)
    target = next(p for p in broken.patterns if p.pattern_id == pattern.pattern_id)
    target.occurrences[1].substitution[0].term = target.occurrences[0].substitution[0].term
    assert any("does not restore" in p for p in check_patterns(broken))


def test_invalid_substitutions_and_guards_are_reported(tmp_path: Path) -> None:
    result = generalize(tmp_path)
    for mutate, expected in (
        (lambda p: p.occurrences[0].substitution.clear(), "substitution binds"),
        (lambda p: p.variables.append(p.variables[0].model_copy(update={"name": "v9"})), "declared variables"),
        (lambda p: setattr(p.occurrences[1].guard, "condition", Cond(op="leaf", condition_id="C_9999_99")), "not defined"),
        (lambda p: setattr(p.support, "documents", 5), "support"),
    ):
        broken = copy.deepcopy(result.patterns)
        mutate(next(p for p in broken.patterns if p.variables and len(p.occurrences) == 2 and p.occurrences[1].guard.condition))
        assert any(expected in problem for problem in check_patterns(broken)), expected
    with pytest.raises(ValidationError):
        Cond(op="leaf", condition_id="C_0001_01", children=[Cond(op="leaf", condition_id="C_0001_02")])
    with pytest.raises(ValidationError):
        Cond(op="not", children=[])


def test_only_a_matching_extraction_snapshot_is_accepted(tmp_path: Path) -> None:
    inputs, profiles, align = pipeline(tmp_path, ("dev-policy-c", "dev-policy-d"))
    with pytest.raises(ValueError, match="not the inputs"):
        run_generalize(inputs[:1], profiles, align, tmp_path / "x", ["test"])
    assert not (tmp_path / "x").exists()
    with pytest.raises(FileExistsError):
        run_generalize(inputs, profiles, align, tmp_path / "align", ["test"])
    with pytest.raises(FileNotFoundError):
        run_generalize(inputs, profiles, tmp_path / "profiles", tmp_path / "y", ["test"])


def test_a_neighboring_legacy_ontology_cannot_change_the_patterns(tmp_path: Path) -> None:
    inputs, profiles, align = pipeline(tmp_path)
    plain = run_generalize(inputs, profiles, align, tmp_path / "plain", ["test"])
    (Path(inputs[0]) / "ontology.json").write_text('{"version": "0.1", "terms": [{"id": "Paystub", "broader": "Anything"}]}')
    with_legacy = run_generalize(inputs, profiles, align, tmp_path / "legacy", ["test"])
    assert with_legacy.patterns.model_dump() == plain.patterns.model_dump()


def test_cli_artifacts_validate_against_the_exported_schema(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    inputs, profiles, align = pipeline(tmp_path)
    out = tmp_path / "cli"
    arguments = [a for i in inputs for a in ("--input", i)]
    assert main(["generalize", *arguments, "--profiles", str(profiles), "--align-dir", str(align), "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["generalize-manifest.json", "patterns.json"]
    assert main(["validate", str(out / "patterns.json")]) == 0
    document = json.loads((out / "patterns.json").read_text())
    jsonschema.Draft202012Validator(json.loads((GENERATED / "patterns.schema.json").read_text())).validate(document)
    jsonschema.Draft202012Validator(json.loads((GENERATED / "generalize-manifest.schema.json").read_text())).validate(
        json.loads((out / "generalize-manifest.json").read_text()),
    )
    assert ": null" not in (out / "patterns.json").read_text() and document["format_version"] == "ontology-patterns/1.0"
    # a second run never overwrites; a corrupted artifact fails validation
    assert main(["generalize", *arguments, "--profiles", str(profiles), "--align-dir", str(align), "--out", str(out)]) == 1
    document["patterns"][0]["occurrences"][0]["substitution"] = []
    (out / "broken.json").write_text(json.dumps(document))
    assert main(["validate", str(out / "broken.json")]) == 1
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.Draft202012Validator(json.loads((GENERATED / "patterns.schema.json").read_text())).validate({**document, "patterns": [{"kind": "event"}]})
    assert PatternsFile.model_validate(json.loads((out / "patterns.json").read_text())).mode == "anti_unification"
