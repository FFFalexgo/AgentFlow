"""Offline tests for Stage 5: incremental update, counterexample-guided validation and local release.

Development data only (fixture_builder policies C, D and E; nothing real), run through the real profile, align,
generalize and build stages with no model and no database. The probes are the committed development probe set.
"""

import copy
import json
from pathlib import Path

import jsonschema
import pytest

from p2g.policy2knowledge.ontology import gate
from p2g.policy2knowledge.ontology.cli import main
from p2g.policy2knowledge.ontology.draft import run_build
from p2g.policy2knowledge.ontology.gate import PublishRefused, check, publish, read_candidate
from p2g.policy2knowledge.ontology.update import UpdateResult, read_release, run_update
from p2g.policy2knowledge.schemas.ontology.probes import GateReport, ProbesFile
from p2g.policy2knowledge.schemas.ontology.build import DraftMapping
from p2g.policy2knowledge.schemas.ontology.release import ReleaseMappingsFile

import fixture_builder as fb

GENERATED = Path(__file__).parents[2] / "schemas" / "generated" / "ontology"
FIXTURES = Path(__file__).parent / "fixtures"
NOA, PAY, PITR, T4 = fb.NOA, fb.PAY, fb.PITR, fb.T4
C, D = "dev-policy-c-v1", "dev-policy-d-v1"
SINGLE_ONLY = f"constraint:local:{C}:R_L0002_01:condition:{fb.SOURCES}"


class Lab:
    """One temporary workspace: extraction runs, candidate directories and a local release history."""

    def __init__(self, tmp: Path):
        self.tmp, self.root = tmp, tmp / "releases"

    def run(self, name: str, files: dict) -> str:
        path = self.tmp / "runs" / name
        if not path.exists():
            fb.write_run(path, files)
        return str(path)

    def file(self, name: str, content: dict) -> Path:
        path = self.tmp / name
        path.write_text(json.dumps(content))
        return path

    def decisions(self, name: str, *decisions: dict) -> Path:
        return self.file(f"{name}.json", {
            "artifact": "ontology-review-decisions", "format_version": "ontology-review-decisions/1.0",
            "decisions_id": name, "decisions_version": "1", "decisions": list(decisions),
        })

    def update(self, out: str, inputs: list[str], base: str | None = "v1", **options) -> UpdateResult:
        """An update of release `base` (default v1); base=None is a cold start."""
        return run_update(inputs, self.tmp / out, ["test"], base=self.root / base if base else None, **options)

    def check(self, out: str, probes: dict | None = None, full: bool = False) -> GateReport:
        return check(read_candidate(self.tmp / out), ProbesFile.model_validate(probes or fb.probes()), full=full)

    def publish(self, out: str, release_id: str, probes: dict | None = None):
        return publish(self.tmp / out, self.file(f"probes-{out}.json", probes or fb.probes()), self.root, release_id, ["test"])


@pytest.fixture
def lab(tmp_path: Path) -> Lab:
    """Release v1: a cold start from policies C and D with the reviewer's approvals, validated by the probes."""
    lab = Lab(tmp_path)
    lab.c, lab.d = lab.run("c", fb.policy_c()), lab.run("d", fb.policy_d())
    lab.update("cand-v1", [lab.c, lab.d], base=None, decisions=lab.file("decisions-v1.json", fb.decisions_v1()))
    lab.publish("cand-v1", "v1")
    return lab


def probe(report: GateReport, probe_id: str):
    return next(p for p in report.probes if p.probe_id == probe_id)


def case(report: GateReport, probe_id: str, case_id: str):
    return next(c for c in probe(report, probe_id).cases if c.case_id == case_id)


def paths(answer) -> list[tuple]:
    return sorted((p.status, tuple((r.concept, r.role, tuple(r.qualifiers)) for r in p.requires), tuple(g.outcome for g in p.guards)) for p in answer.paths)


def kinds(result: UpdateResult) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for c in result.changeset.changes:
        out.setdefault(c.element_id, []).append(c.kind)
    return out


def snapshot(directory: Path) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(directory.iterdir())}


def revised_probes(months: int) -> dict:
    """A deliberate source revision: the reviewer states the changed expected answers explicitly (probe set v2)."""
    probes = copy.deepcopy(fb.probes())
    probes["probe_set_version"] = "2"
    coverage = next(p for p in probes["probes"] if p["probe_id"] == "shared-coverage-period")
    for c in coverage["vary"]["cases"]:
        if c["case_id"] == "covered":
            c["value"]["value"] = months
        for path in c["expected"]["paths"]:
            for g in path["guards"]:
                g["value"] = f"{months} months"
    return probes


def test_cold_start_release_answers_the_document_alternatives(lab: Lab) -> None:
    v1 = read_release(lab.root / "v1")
    report = v1.validation
    assert v1.ontology.status == "released" and v1.ontology.release_id == "v1" and report.status == "publishable"
    assert {p.probe_id: p.status for p in report.probes} == dict.fromkeys(("option-1-noa-alone", "multiple-sources-paths", "shared-coverage-period"), "pass")
    # In Option 1 the NOA alone needs a single source; the sibling Paystub alternative has no such restriction.
    assert paths(case(report, "option-1-noa-alone", "multiple").actual) == [
        ("eligible", ((PAY, fb.PRIMARY, ()),), ()), ("ineligible", ((NOA, fb.PRIMARY, ("alone",)),), ("false",)),
    ]
    # Unknown is never read as false: the guarded path stays unknown, the unguarded one eligible.
    assert [p[0] for p in paths(case(report, "option-1-noa-alone", "unknown").actual)] == ["eligible", "unknown"]
    # Multiple sources: NOA with the corresponding PITR, or NOA with a Paystub; PITR is not required on the other path.
    multiple = paths(case(report, "multiple-sources-paths", "multiple").actual)
    assert [p[1] for p in multiple] == [
        ((NOA, fb.PRIMARY, ()), (PAY, fb.SUPPORTING, ())), ((NOA, fb.PRIMARY, ()), (PITR, fb.SUPPORTING, ("corresponding",))),
    ]
    assert not probe(report, "option-1-noa-alone").notes  # the paired cases make the guard true, false and unknown
    assert report.behavior_scope == "full" and "cold start" in report.behavior_reason
    assert main(["validate", str(lab.root / "v1")]) == 0
    for name, schema in (("ontology.json", "release"), ("mappings.json", "release-mappings"), ("review.json", "release-review"),
                         ("changeset.json", "changeset"), ("validation.json", "release-validation"), ("probes.json", "probes"),
                         ("manifest.json", "release-manifest")):
        text = (lab.root / "v1" / name).read_text()
        jsonschema.Draft202012Validator(json.loads((GENERATED / f"{schema}.schema.json").read_text())).validate(json.loads(text))
        assert ": null" not in text


def test_reapplying_the_same_inputs_creates_no_change_and_no_version(lab: Lab) -> None:
    result = lab.update("same", [lab.c])  # D is not named: carried forward, not deleted
    assert result.changeset.changes == [] and {s.input_id: (s.change, s.named) for s in result.candidate.ontology.sources} == {
        C: ("unchanged", True), D: ("unchanged", False),
    }
    base = read_release(lab.root / "v1").ontology
    fields = ("concepts", "properties", "predicates", "hierarchy", "enumerations", "constraints", "identities")
    assert {f: getattr(result.candidate.ontology, f) for f in fields} == {f: getattr(base, f) for f in fields}
    report = lab.check("same")
    assert report.status == "publishable" and report.behavior_scope == "affected"
    assert {p.mode for p in report.probes} == {"carried_forward"}
    with pytest.raises(PublishRefused, match="no change against release v1"):
        lab.publish("same", "v2")
    assert sorted(p.name for p in lab.root.iterdir()) == ["v1"]


def test_input_order_and_worker_count_do_not_change_the_candidate(lab: Lab) -> None:
    e = lab.run("e", fb.policy_e())
    serial = lab.update("serial", [lab.c, e])
    parallel = lab.update("parallel", [e, lab.c], workers=4)
    for name in ("ontology", "mappings", "review"):
        assert getattr(serial.candidate, name).model_dump() == getattr(parallel.candidate, name).model_dump()
    assert serial.changeset.model_dump() == parallel.changeset.model_dump()


def test_a_new_alias_joins_the_released_term_and_a_new_meaning_gets_its_own(lab: Lab) -> None:
    result = lab.update("with-e", [lab.run("e", fb.policy_e())])
    found = kinds(result)
    assert found[NOA] == ["members_added", "support_changed"]  # a new spelling and its new evidence, nothing else
    assert json.loads(next(c.after for c in result.changeset.changes if c.element_id == NOA and c.kind == "members_added")) == ["type:noa"]
    assert "term:type:noa" not in {c.concept_id for c in result.candidate.ontology.concepts}  # an alias, not a new term
    entries = {e.element_id: e for e in result.candidate.review.entries}
    assert entries["term:type:bank_statement"].draft_outcome in ("accepted", "proposed")  # a new meaning, its own term
    assert all(c.resolved for c in result.changeset.changes)
    affected = lab.check("with-e")
    full = lab.check("with-e", full=True)
    assert {p.probe_id: p.status for p in affected.probes} == {p.probe_id: p.status for p in full.probes}
    assert probe(affected, "shared-coverage-period").mode == "carried_forward"  # reads nothing the change touched
    assert probe(affected, "option-1-noa-alone").mode == "evaluated" and probe(affected, "option-1-noa-alone").compared_with_base


def test_a_pure_threshold_revision_updates_local_rules_without_a_new_shared_class(lab: Lab) -> None:
    result = lab.update("months", [lab.run("d18", fb.policy_d(revision=2, months=18))])
    assert {s.input_id: s.change for s in result.candidate.ontology.sources} == {C: "unchanged", D: "changed"}
    found = {k for ks in kinds(result).values() for k in ks}
    assert found <= {"local_constraint_changed", "support_changed"} and "local_constraint_changed" in found
    local = [c for c in result.changeset.changes if c.kind == "local_constraint_changed"]
    assert len(local) == 2 and all(json.loads(c.before)["value"]["value"] == 12 and json.loads(c.after)["value"]["value"] == 18 for c in local)
    assert {c.concept_id for c in result.candidate.ontology.concepts} == {c.concept_id for c in read_release(lab.root / "v1").ontology.concepts}
    # the old expected answer no longer holds for the revised source, and the policy version changed: no base comparison
    stale = lab.check("months")
    coverage = probe(stale, "shared-coverage-period")
    assert stale.status == "blocked" and coverage.status == "fail" and not coverage.compared_with_base
    assert coverage.counterexample.classification == "invalid_change"
    # the deliberate change made explicit in the probe set passes and publishes
    assert lab.check("months", revised_probes(18)).status == "publishable"
    assert lab.publish("months", "v2", revised_probes(18)).manifest.base_release == "v1"


def test_dropping_the_shared_qualifier_from_one_branch_is_caught(lab: Lab) -> None:
    lab.update("dropped", [lab.run("d-dropped", fb.policy_d(drop_shared_guard=True, revision=2))])
    report = lab.check("dropped")
    coverage = probe(report, "shared-coverage-period")
    assert report.status == "blocked" and coverage.status == "fail"
    # every case differs: the guard is part of the answer even where the status happens to agree
    assert {c.case_id: c.status for c in coverage.cases} == {"covered": "fail", "short": "fail", "unknown": "fail"}
    x = coverage.counterexample
    assert x.case_id == "unknown" and [f.value for f in x.facts] == [None]  # the smallest failing case: nothing known
    assert [(p.status, p.requires[0].concept, p.guards) for p in x.actual] == [("eligible", PAY, [])]  # unguarded: wrongly eligible
    assert [(p.status, p.requires[0].concept) for p in x.expected] == [("unknown", PAY)]
    assert {r.record_id for r in x.sources} == {"R_L0002_02"}


def test_a_semantic_merge_that_erases_a_distinction_is_rejected_with_a_counterexample(lab: Lab) -> None:
    merge = lab.decisions("merge", {"decision_id": "merge-pitr", "action": "merge", "element_id": PITR, "into": NOA, "rationale": "same document?"})
    result = lab.update("merged", [], decisions=merge)
    change = next(c for c in result.changeset.changes if c.element_id == PITR)
    assert change.kind == "merged" and change.resolved and change.decision_ids == ["merge-pitr"]
    assert next(c for c in result.changeset.requirements if c.check == "behavior").scope == "full"
    report = lab.check("merged")
    paths_probe = probe(report, "multiple-sources-paths")
    assert report.status == "blocked" and paths_probe.status == "fail" and paths_probe.counterexample.classification == "invalid_change"
    assert any(f"resolve to {NOA}" in n for c in paths_probe.cases for n in c.notes)
    assert "merge-pitr" in paths_probe.counterexample.changes and "merge-pitr" in report.reconsider
    before = snapshot(lab.root / "v1")
    with pytest.raises(PublishRefused, match="blocked"):
        lab.publish("merged", "v2")
    assert snapshot(lab.root / "v1") == before and sorted(p.name for p in lab.root.iterdir()) == ["v1"]


def test_a_role_collapse_is_rejected(lab: Lab) -> None:
    merge = lab.decisions("roles", {"decision_id": "one-role", "action": "merge", "element_id": fb.SUPPORTING, "into": fb.PRIMARY, "rationale": "roles?"})
    lab.update("roles", [], decisions=merge)
    report = lab.check("roles")
    assert probe(report, "multiple-sources-paths").status == "fail" and probe(report, "option-1-noa-alone").status == "pass"


def test_a_promoted_restriction_changes_an_observable_answer(lab: Lab) -> None:
    promote = lab.decisions("promote", {"decision_id": "single-everywhere", "action": "promote", "element_id": SINGLE_ONLY, "rationale": "promote"})
    result = lab.update("promoted", [], decisions=promote)
    axiom = next(c for c in result.candidate.ontology.constraints if c.constraint_id == SINGLE_ONLY)
    assert axiom.level == "ontology_axiom" and axiom.justification == "review_decision" and axiom.scope is None
    change = next(c for c in result.changeset.changes if c.element_id == SINGLE_ONLY)
    assert (change.kind, change.impact, change.resolved) == ("promoted", "high", True)
    report = lab.check("promoted")
    option = probe(report, "option-1-noa-alone")
    assert option.status == "fail" and option.compared_with_base  # source C is unchanged: same inputs, base vs candidate
    unknown = case(report, "option-1-noa-alone", "unknown")
    assert unknown.classification == "regression" and [p[0] for p in paths(unknown.actual)] == ["eligible", "eligible"]
    assert case(report, "option-1-noa-alone", "multiple").actual.inconsistent == [SINGLE_ONLY]


def test_a_mutated_mapping_changes_an_observable_answer_and_an_unmapped_guard_stays_unresolved(lab: Lab) -> None:
    lab.update("mutant", [])
    path = lab.tmp / "mutant" / "mappings.json"
    mappings = ReleaseMappingsFile.model_validate_json(path.read_text())

    def mutate(match, update) -> None:
        mappings.mappings = [DraftMapping.model_validate({**m.model_dump(mode="json"), **update}) if match(m) else m for m in mappings.mappings]
        path.write_text(mappings.model_dump_json(exclude_none=True))

    mutate(lambda m: (m.at.input_id, m.at.record_id, m.candidate_id) == (C, "ENT_L0002_01", "type:notice_of_assessment"),
           {"target": {"element_id": PAY, "element_kind": "concept", "revision": mappings.revision}})
    report = lab.check("mutant", full=True)
    option = probe(report, "option-1-noa-alone")
    assert option.status == "fail" and option.counterexample.classification == "regression"
    assert {r.record_id for r in option.counterexample.sources} >= {"R_L0002_01"}
    with pytest.raises(PublishRefused):  # publication always reruns the whole probe set
        lab.publish("mutant", "v2")
    mutate(lambda m: (m.at.input_id, m.at.record_id, m.at.path) == (D, "R_L0002_02", "condition"), {"target": None, "review": "deferred"})
    coverage = probe(lab.check("mutant", full=True), "shared-coverage-period")
    assert coverage.status == "unresolved" and {c.status for c in coverage.cases} == {"unresolved"}
    assert any(p.requires[0].concept == PAY and p.guards[0].property is None and p.status != "ineligible"
               for c in coverage.cases for p in c.actual.paths)


def test_retiring_a_source_removes_its_support_only(lab: Lab) -> None:
    result = lab.update("retire", [], retire=[D])
    found = kinds(result)
    paystub = next(c for c in result.changeset.changes if c.element_id == PAY)
    assert found[PAY] == ["support_changed"] and paystub.added == [] and {o.input_id for o in paystub.revoked} == {D}
    assert found[T4] == ["support_lost"] and found[fb.COVERAGE] == ["support_lost"]
    assert NOA not in found and PITR not in found and fb.PRIMARY not in found  # supported by C alone: untouched
    report = lab.check("retire")
    assert report.status == "blocked" and probe(report, "shared-coverage-period").status == "untested"
    assert {c.split(":")[2] for c in report.reconsider if c.startswith("change:support_lost")} == {"term"}
    retire = lab.decisions("retire", *[
        {"decision_id": f"retire-{n}", "action": "retire", "element_id": e, "rationale": "only policy D stated it"}
        for n, e in enumerate((T4, fb.COVERAGE))
    ])
    probes = copy.deepcopy(fb.probes())
    probes["probe_set_version"], probes["probes"] = "2", [p for p in probes["probes"] if p["input_id"] != D]
    lab.update("retire-decided", [], retire=[D], decisions=retire)
    assert lab.check("retire-decided", probes).status == "publishable"
    v2 = lab.publish("retire-decided", "v2", probes)
    released = read_release(v2.path).ontology
    assert {s.input_id: s.status for s in released.sources} == {C: "active", D: "retired"}
    assert {(m.kind, m.element_id, m.release) for m in released.migrations} == {("retire", T4, "v2"), ("retire", fb.COVERAGE, "v2")}
    assert PAY in {c.concept_id for c in released.concepts} and T4 not in {c.concept_id for c in released.concepts}


def test_a_changed_definition_needs_an_explicit_decision(lab: Lab) -> None:
    revised = lab.run("c-def", fb.policy_c(revision=2, definition="A Notice of Assessment is an Income Document issued by the tax agency."))
    lab.update("redefined", [revised])
    report = lab.check("redefined")
    assert report.status == "blocked" and {c.name for c in report.checks if c.status == "fail"} == {"changes"}
    redefine = lab.decisions("redefine", {"decision_id": "noa-def", "action": "redefine", "element_id": NOA, "rationale": "reviewed wording"})
    result = lab.update("redefined-ok", [revised], decisions=redefine)
    assert next(c for c in result.changeset.changes if c.kind == "definition_changed").decision_ids == ["noa-def"]
    assert lab.check("redefined-ok").status == "publishable"


def test_failed_publication_leaves_the_previous_release_intact(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    before = snapshot(lab.root / "v1")
    lab.update("months", [lab.run("d18", fb.policy_d(revision=2, months=18))])
    with pytest.raises(PublishRefused, match="already exists"):
        lab.publish("months", "v1", revised_probes(18))
    with pytest.raises(PublishRefused, match="blocked"):
        lab.publish("months", "v2")  # stale expectations: probes fail
    calls = []

    def failing(path, model):
        calls.append(path)
        if len(calls) == 3:
            raise OSError("disk full")
        return original(path, model)

    original = gate.write_json
    monkeypatch.setattr(gate, "write_json", failing)
    with pytest.raises(OSError, match="disk full"):
        lab.publish("months", "v2", revised_probes(18))
    monkeypatch.undo()
    assert sorted(p.name for p in lab.root.iterdir()) == ["v1"] and snapshot(lab.root / "v1") == before
    assert read_release(lab.root / "v1").ontology.release_id == "v1"
    lab.publish("months", "v2", revised_probes(18))
    lab.update("on-v1", [lab.run("e", fb.policy_e())], base="v1")
    with pytest.raises(PublishRefused, match="stale base"):
        lab.publish("on-v1", "v3")
    assert snapshot(lab.root / "v1") == before


def test_update_inputs_and_decisions_are_checked_before_anything_is_written(lab: Lab) -> None:
    bad = [
        ([], {"decisions": lab.decisions("kinds", {"decision_id": "x", "action": "merge", "element_id": fb.PRIMARY, "into": NOA, "rationale": "r"})}, "same kind"),
        ([], {"retire": ["dev-policy-x-v1"]}, "not active"),
        ([], {"decisions": lab.decisions("obs", {"decision_id": "x", "action": "approve", "rationale": "r",
                                                 "element_id": f"constraint:endpoint:{fb.PROVIDE}:object:{PAY}"})}, "observed pattern"),
        ([], {"decisions": lab.decisions("ghost", {"decision_id": "x", "action": "retire", "element_id": "term:type:ghost", "rationale": "r"})}, "not published"),
    ]
    for inputs, options, message in bad:
        with pytest.raises(ValueError, match=message):
            lab.update("bad", inputs, **options)
        assert not (lab.tmp / "bad").exists()
    with pytest.raises(ValueError, match="give --base"):
        lab.update("bad", [lab.c], base=None, decisions=lab.decisions("nobase", {"decision_id": "x", "action": "retire", "element_id": NOA, "rationale": "r"}))
    # a carried source that changed on disk must be declared, never silently re-read
    fb.write_run(lab.tmp / "runs" / "d-moved", fb.policy_d(revision=3))
    d_path = Path(lab.d)
    d_path.rename(lab.tmp / "runs" / "d-old")
    (lab.tmp / "runs" / "d-moved").rename(d_path)
    with pytest.raises(ValueError, match="not the run the base release used"):
        lab.update("bad", [])
    assert lab.update("declared", [lab.d]).candidate.ontology.sources[1].change == "changed"


def test_a_seed_may_reuse_an_induced_id_only_with_its_candidate(tmp_path: Path) -> None:
    seed = tmp_path / "seed.json"
    seed.write_text(json.dumps({"artifact": "ontology-seed", "format_version": "ontology-seed/1.0", "seed_id": "s", "seed_version": "1",
                                "terms": [{"term_id": "term:type:paystub", "kind": "type", "label": "Paystub"}]}))
    run = fb.write_run(tmp_path / "c", fb.policy_c())
    with pytest.raises(ValueError, match="reserved for induced terms"):
        run_build([str(run)], tmp_path / "out", ["test"], seed=seed)
    assert not (tmp_path / "out").exists()


def test_cli_update_check_publish_on_the_committed_fixtures(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    stage5 = FIXTURES / "stage5"
    candidate, releases = tmp_path / "cand", tmp_path / "releases"
    arguments = ["update", "--input", str(FIXTURES / "dev-policy-c"), "--input", str(FIXTURES / "dev-policy-d"),
                 "--decisions", str(stage5 / "decisions-v1.json"), "--out", str(candidate), "--offline"]
    assert main(arguments) == 0 and "a candidate, not a release" in capsys.readouterr().out
    assert main(["check", str(candidate)]) == 1  # no probe set: behaviour is required
    assert main(["check", str(candidate), "--probes", str(stage5 / "probes.json"), "--report", str(tmp_path / "report.json")]) == 0
    assert json.loads((tmp_path / "report.json").read_text())["status"] == "publishable"
    publish_args = ["publish", str(candidate), "--probes", str(stage5 / "probes.json"), "--releases", str(releases), "--release-id", "v1"]
    assert main(publish_args) == 0 and main(publish_args) == 1  # never overwritten
    assert main(["validate", str(releases / "v1")]) == 0
    for name, schema in (("candidate.json", "release"), ("changeset.json", "changeset"), ("manifest.json", "update-manifest"),
                         ("review.json", "release-review"), ("mappings.json", "release-mappings")):
        jsonschema.Draft202012Validator(json.loads((GENERATED / f"{schema}.schema.json").read_text())).validate(json.loads((candidate / name).read_text()))
    for name, schema in (("probes.json", "probes"), ("decisions-v1.json", "review-decisions")):
        jsonschema.Draft202012Validator(json.loads((GENERATED / f"{schema}.schema.json").read_text())).validate(json.loads((stage5 / name).read_text()))
