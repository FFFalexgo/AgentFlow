"""Offline tests for Stage 1: extraction results -> candidate profiles. All data is the synthetic development fixture."""

import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import jsonschema
import pytest
from pydantic import ValidationError

from p2g.policy2knowledge import schema_export
from p2g.policy2knowledge.ontology.cli import main
from p2g.policy2knowledge.ontology.induction.profiling import InsufficientInput, LoadedInput, profile_inputs
from p2g.policy2knowledge.ontology.persistence import load_input, read_profiles
from p2g.policy2knowledge.ontology.pipeline import run_profile
from p2g.policy2knowledge.schemas.ontology.build import ProfilesFile
from p2g.policy2knowledge.kg_extraction.graph_db import InvalidResult, load_extraction, load_result

import fixture_builder as fb


PACKAGE = Path(__file__).parents[2]
FIXTURES = fb.FIXTURES
GENERATED = PACKAGE / "schemas" / "generated" / "ontology"


@pytest.fixture
def runs(tmp_path: Path) -> tuple[Path, Path]:
    return fb.write_run(tmp_path / "a", fb.policy_a()), fb.write_run(tmp_path / "b", fb.policy_b())


def profile(tmp_path: Path, *inputs: Path | str, name: str = "out") -> ProfilesFile:
    return run_profile([str(i) for i in inputs], tmp_path / name, ["test"])


def by_id(artifact: ProfilesFile) -> dict:
    return {c.candidate_id: c for c in artifact.candidates}


def findings(artifact: ProfilesFile, code: str) -> list:
    return [f for f in artifact.findings if f.code == code]


def test_committed_fixture_runs_without_credentials(tmp_path: Path) -> None:
    out = tmp_path / "profiles"
    assert main(["profile", "--input", str(FIXTURES / "dev-policy-a"), "--input", str(FIXTURES / "dev-policy-b"), "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["build-manifest.json", "profiles.json"]
    assert main(["validate", str(out / "profiles.json")]) == 0
    document = json.loads((out / "profiles.json").read_text())
    jsonschema.Draft202012Validator(json.loads((GENERATED / "profiles.schema.json").read_text())).validate(document)
    jsonschema.Draft202012Validator(json.loads((GENERATED / "build-manifest.schema.json").read_text())).validate(
        json.loads((out / "build-manifest.json").read_text()),
    )
    assert ": null" not in (out / "profiles.json").read_text()
    assert document["format_version"] == "ontology-profiles/1.0" and document["extraction_schema_version"] == "2.5"


def test_same_local_ids_in_two_documents_stay_separate(runs: tuple[Path, Path], tmp_path: Path) -> None:
    candidates = by_id(profile(tmp_path, *runs))
    paystub = candidates["type:paystub"]
    owners = {(o.at.input_id, o.at.record_id) for o in paystub.observations}
    assert owners == {("dev-policy-a-v1", "ENT_L0002_02"), ("dev-policy-b-v1", "ENT_L0002_01")}
    assert paystub.stats.documents == 2 and paystub.stats.occurrences == 2


def test_one_type_plays_primary_and_secondary_roles_without_duplicating_the_type(runs: tuple[Path, Path], tmp_path: Path) -> None:
    candidates = by_id(profile(tmp_path, *runs))
    assert sum(c.kind == "type" and c.key == "paystub" for c in candidates.values()) == 1
    for role in ("primary_document", "secondary_document"):
        played = [o for o in candidates[f"role:{role}"].observations if o.via == "played"]
        assert played and all(
            any(p.label == "Paystub" and p.type_keys == ["paystub"] for p in o.players) for o in played
        )
    assert candidates["role:primary_document"].qualifies[0].label == "Document"


def test_shared_wording_with_different_bindings_is_not_merged(runs: tuple[Path, Path], tmp_path: Path) -> None:
    candidates = by_id(profile(tmp_path, *runs))
    owners = {c.owner_type for c in candidates.values() if c.kind == "property" and c.attribute == "sourceCount"}
    assert owners == {"application", "applicant", "borrower"}
    conditions = candidates["property:application.sourcecount"].observations
    uses = {(o.at.record_id, o.use, o.context.branch) for o in conditions}
    # One condition, read by two rules on opposite branches and by a claim: three separate occurrences.
    assert ("R_L0003_01", "condition_read", "yes") in uses and ("R_L0003_02", "condition_read", "no") in uses
    assert ("CL_L0002_02", "condition_read", None) in uses


def test_nested_boolean_scope_branch_gates_and_alternatives(runs: tuple[Path, Path], tmp_path: Path) -> None:
    candidates = by_id(profile(tmp_path, *runs))
    student = candidates["property:applicant.isstudent"].observations[0]
    age = candidates["property:paystub.agedays"].observations[0]
    assert (student.at.path, student.negated, age.at.path, age.negated) == (
        "condition.all[0].not", True, "condition.all[1]", False,
    )
    assert student.context.condition_ids == ["C_0004_01", "C_0004_02"] and student.context.branch == "yes"
    assert [(g.condition, g.branch, g.relation) for g in student.context.gates] == [("C_0004_02", "yes", "E_L0003_01")]
    claim = candidates["relation:acceptssecondarydocument"].observations[0]
    assert [(b.bundle, b.kind, b.operator, b.role) for b in claim.context.bundles] == [("B_L0002_01", "alternatives", "any", "member")]
    assert claim.context.scope_ids == [] and claim.context.condition_status == "conditional"
    assert claim.source_predicate == "may be"


def test_orphan_definition_is_profiled_and_reported(runs: tuple[Path, Path], tmp_path: Path) -> None:
    artifact = profile(tmp_path, *runs)
    assert by_id(artifact)["relation:isa"].observations[0].at.record_id == "CL_L0007_01"
    orphans = {f.at.record_id for f in findings(artifact, "orphan_information")}
    assert "I_L0007_01" in orphans and "I_L0002_01" not in orphans
    assert [f.at.record_id for f in findings(artifact, "information_without_semantics")] == ["I_L0008_01"]
    assert [f.at.record_id for f in findings(artifact, "condition_unrepresented")] == ["C_0004_03"]
    assert [f.at.record_id for f in findings(artifact, "condition_unused")] == ["C_0009_01"]


def test_a_mention_is_not_a_write(runs: tuple[Path, Path], tmp_path: Path) -> None:
    candidates = by_id(profile(tmp_path, *runs))
    gross = {u.label: u.count for u in candidates["property:application.grossincome"].uses}
    net = {u.label: u.count for u in candidates["property:application.netincome"].uses}
    assert gross == {"action_input": 1, "calculation_input": 1, "claim_subject": 1}
    assert net == {"action_output": 1, "calculation_output": 1}
    assert {a.label for a in candidates["type:application"].attributes} == {"sourceCount", "grossIncome", "netIncome", "deductions"}
    assert candidates["type:application"].units[0].label == "CAD"


def test_unresolved_claim_is_kept_but_never_promotable(runs: tuple[Path, Path], tmp_path: Path) -> None:
    artifact = profile(tmp_path, *runs)
    relation = by_id(artifact)["relation:mayhavefee"]
    observation = relation.observations[0]
    assert (observation.promotable, observation.exclusion) == (False, "unresolved_claim")
    assert relation.stats.promotable_occurrences == 0 and relation.stats.occurrences == 1
    assert [f.severity for f in findings(artifact, "unresolved_claim")] == ["warning"]


def test_unmatched_unresolved_claim_is_reported_even_without_loader_enforcement(runs: tuple[Path, Path]) -> None:
    loaded = load_input(str(runs[0]))
    stripped = loaded.result.model_copy(update={"issues": []})
    _, _, found = profile_inputs([LoadedInput(loaded.input_id, loaded.path, stripped, loaded.manifest, loaded.files_read)])
    assert [(f.code, f.severity) for f in found if f.code.startswith("unresolved")] == [("unresolved_claim_without_issue", "error")]


def test_inferred_action_is_not_semantic_evidence(runs: tuple[Path, Path], tmp_path: Path) -> None:
    artifact = profile(tmp_path, *runs)
    assert "R_L0003_03_inf" not in json.dumps([c.model_dump(mode="json") for c in artifact.candidates])
    assert [f.at.record_id for f in findings(artifact, "inferred_rule_excluded")] == ["R_L0003_03_inf"]
    assert not any("do nothing" in c.model_dump_json() for c in artifact.candidates)


def test_evidence_quality_separates_ambiguous_from_missing_mentions(runs: tuple[Path, Path], tmp_path: Path) -> None:
    artifact = profile(tmp_path, *runs)
    assert {f.at.record_id for f in findings(artifact, "evidence_ambiguous_span")} == {"CL_L0002_01", "CL_L0009_01", "ENT_L0002_02"}
    assert [f.at.record_id for f in findings(artifact, "evidence_mention_not_found")] == ["CL_L0002_02"]
    ambiguous = by_id(artifact)["relation:includes"].observations[0].evidence[0]
    assert (ambiguous.status, ambiguous.line, ambiguous.span) == ("ambiguous_span", 9, None)
    assert ambiguous.line_text.startswith("Income includes")


def test_three_counts_are_kept_apart(runs: tuple[Path, Path], tmp_path: Path) -> None:
    single = by_id(profile(tmp_path, *runs))["value:enumeration:single"]
    # Five uses in two documents, on three distinct lines. Line 3 of both documents has the same text; the text
    # of line 10 is not carried by the extraction, so it cannot be called a repeat.
    assert (single.stats.occurrences, single.stats.documents, single.stats.statements, single.stats.repeated_statements) == (5, 2, 3, 1)


def test_aliases_units_and_signatures_come_from_the_extraction(runs: tuple[Path, Path], tmp_path: Path) -> None:
    candidates = by_id(profile(tmp_path, *runs))
    assert [(a.label, a.count) for a in candidates["type:notice_of_assessment"].aliases] == [("NOA", 1)]
    assert candidates["value:quantity:90:days"].unit == "days"
    signature = candidates["relation:hasprimarydocument"].signatures[0]
    assert (signature.subject.entity_kind, signature.subject.type_keys, signature.object.type_keys) == ("instance", [], ["paystub"])
    accept = candidates["event_type:accept"]
    assert {r.role for r in accept.roles} == {"object", "document_role"} and accept.observations[-1].action.actor == "agent"


def test_graph_statistics_cover_every_record(runs: tuple[Path, Path], tmp_path: Path) -> None:
    profile_a = next(i for i in profile(tmp_path, *runs).inputs if i.input_id == "dev-policy-a-v1")
    assert profile_a.nodes["claim"] == 5 and profile_a.nodes["bundle"] == 1 and profile_a.nodes["entity"] == 11
    assert profile_a.edges["HAS_CLAIM"] == 5 and profile_a.edges["USES_CONDITION"] == 7 and profile_a.edges["CONCERNS"] == 1
    assert profile_a.coverage["rules_with_event"] == 7 and profile_a.coverage["unresolved_claims"] == 1


def test_input_order_does_not_change_the_result(runs: tuple[Path, Path], tmp_path: Path) -> None:
    first = profile(tmp_path, *runs, name="ab")
    second = profile(tmp_path, runs[1], runs[0], name="ba")
    assert first.model_dump_json() == second.model_dump_json()
    assert (tmp_path / "ab" / "profiles.json").read_text() == (tmp_path / "ba" / "profiles.json").read_text()


@pytest.mark.filterwarnings("ignore:CL_L0005_01")
def test_neighboring_ontology_cannot_change_candidates(runs: tuple[Path, Path], tmp_path: Path) -> None:
    before = profile(tmp_path, *runs, name="before")
    (runs[0] / "ontology.json").write_text(json.dumps({"namespace": "ground-truth", "concepts": [{"concept_id": "Passport"}]}))
    (runs[1] / "ontology.json").write_text("{ not json")
    after = profile(tmp_path, *runs, name="after")
    assert before.model_dump_json() == after.model_dump_json()
    assert "passport" not in after.model_dump_json().casefold()
    assert all("ontology.json" not in i.files_read for i in after.inputs)
    load_extraction(runs[0])
    with pytest.raises(InvalidResult):  # the default loader, unchanged, still reads and checks it
        load_result(runs[0])


def test_malformed_reference_fails_and_writes_nothing(runs: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    path = runs[0] / "information.json"
    document = json.loads(path.read_text())
    document["information"][0]["claims"][0]["subject"] = "ENT_L9999_01"
    path.write_text(json.dumps(document))
    out = tmp_path / "out"
    assert main(["profile", "--input", str(runs[0]), "--out", str(out)]) == 1
    assert "unknown entity ENT_L9999_01" in capsys.readouterr().err and not out.exists()


def test_existing_output_is_never_touched(runs: tuple[Path, Path], tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    out = tmp_path / "out"
    out.mkdir()
    (out / "keep.txt").write_text("mine")
    assert main(["profile", "--input", str(runs[0]), "--out", str(out)]) == 1
    assert "already exists" in capsys.readouterr().err and [p.name for p in out.iterdir()] == ["keep.txt"]


@pytest.mark.parametrize("version", ["2.3", "2.4"])
def test_legacy_results_load_but_are_rejected_for_induction(tmp_path: Path, version: str) -> None:
    old = fb.write_run(tmp_path / "old", fb.legacy(fb.policy_a(), version))
    assert load_extraction(old)[1].schema_version == version
    with pytest.raises(InsufficientInput, match=f"schema_version {version} has no entities.*re-run rule extraction"):
        profile(tmp_path, old)


def test_an_empty_25_result_is_not_a_successful_profile(tmp_path: Path) -> None:
    files = fb.policy_a()
    files["entities"]["entities"] = []
    files["bundles"] = {"scopes": [], "bundles": []}
    files["information"]["information"] = []
    files["issues"]["issues"] = []
    files["relations"]["relations"] = []
    for rule in files["atomic-rules"]["rules"]:
        rule.pop("event", None)
    files["conditions"]["conditions"] = []
    files["atomic-rules"]["rules"] = [{**r, "condition": None, "branch": None} for r in files["atomic-rules"]["rules"] if not r["rule_id"].endswith("_inf")]
    with pytest.raises(InsufficientInput, match="empty profile"):
        profile(tmp_path, fb.write_run(tmp_path / "empty", files))


def test_input_identity_must_be_unique_and_explicit_when_metadata_is_missing(tmp_path: Path) -> None:
    files = fb.policy_a()
    files["run-manifest"]["source"] = None
    bare = fb.write_run(tmp_path / "bare", files)
    with pytest.raises(InsufficientInput, match="name the input with --input ID="):
        load_input(str(bare))
    named = load_input(f"first={bare}")
    assert named.input_id == "first"
    twice = [f"same={bare}", f"same={bare}"]
    with pytest.raises(InsufficientInput, match="not unique"):
        profile(tmp_path, *twice)
    both = profile(tmp_path, f"x={bare}", f"y={bare}", name="both")
    assert {i.input_id for i in both.inputs} == {"x", "y"} and by_id(both)["type:paystub"].stats.documents == 2


def test_profiles_artifact_rejects_other_formats_and_unknown_fields(tmp_path: Path) -> None:
    out = tmp_path / "out"
    profile(tmp_path, FIXTURES / "dev-policy-a", FIXTURES / "dev-policy-b", name="out")
    document = json.loads((out / "profiles.json").read_text())
    legacy = tmp_path / "ontology.json"
    legacy.write_text(json.dumps({"version": "0.1", "namespace": "x"}))
    with pytest.raises(ValueError, match="expected 'ontology-profiles/1.0'"):
        read_profiles(legacy)
    for change in (
        lambda d: d.update(surprise=1),
        lambda d: d["candidates"][0].update(kind="mystery"),
        lambda d: d["candidates"][0]["observations"][0].update(promotable=False),
        lambda d: d["candidates"][0]["observations"][0]["at"].pop("input_id"),
    ):
        broken = copy.deepcopy(document)
        change(broken)
        with pytest.raises(ValidationError):
            ProfilesFile.model_validate(broken)


def test_schemas_and_profiling_do_not_need_a_database_or_a_model() -> None:
    code = (
        "import sys, json; from p2g.policy2knowledge.ontology.cli import main\n"
        f"assert main(['profile', '--input', {str(FIXTURES / 'dev-policy-a')!r}, '--out', sys.argv[1]]) == 0\n"
        "print(json.dumps([m for m in ('ladybug', 'boto3', 'langchain_aws') if m in sys.modules]))\n"
    )
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        done = subprocess.run(
            [sys.executable, "-c", code, str(Path(directory) / "out")], capture_output=True, text=True, env=os.environ, check=True,
        )
    assert done.stdout.strip().splitlines()[-1] == "[]"
    code = (
        "import sys; import p2g.policy2knowledge.schemas.ontology.build\n"
        "banned = ('ontology.induction', 'ontology.persistence', 'ontology.pipeline', 'ontology.cli', "
        "'kg_extraction.graph_db', 'kg_extraction.extraction', 'kg_extraction.prompts', 'kg_extraction.validation', "
        "'kg_extraction.bedrock')\n"
        "print(sorted(m for m in sys.modules if m.startswith('p2g.policy2knowledge.') and "
        "any(m.removeprefix('p2g.policy2knowledge.').startswith(x) for x in banned)))\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=os.environ, check=True)
    assert done.stdout.strip() == "[]"


def test_generated_schemas_are_current_and_the_check_catches_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert schema_export.stale("ontology") == []
    copy_dir = tmp_path / "generated" / "ontology"
    shutil.copytree(GENERATED, copy_dir)
    monkeypatch.setattr(schema_export, "GENERATED", tmp_path / "generated")
    assert schema_export.stale("ontology") == []
    (copy_dir / "build-manifest.schema.json").write_text("{}\n")
    (copy_dir / "profiles.schema.json").unlink()
    (copy_dir / "extra.schema.json").write_text("{}\n")
    problems = schema_export.stale("ontology")
    assert sum(p.startswith("stale:") for p in problems) == 2 and any(p.startswith("unexpected:") for p in problems)
    broken = copy_dir / "profiles.schema.json"
    broken.write_text(json.dumps({"properties": {"a": {"$ref": "#/$defs/Missing"}}}))
    assert any("broken reference" in p and "#/$defs/Missing" in p for p in schema_export.stale("ontology"))
