"""Stage 5 validation and local publication of a candidate.

`check` and `publish` read one candidate directory as a consistent snapshot (every file names the same revision, base
and sources; the base release is the one the update read; each active source on disk is still the run the update
used). Four independent checks follow, then the behavioural one:
- structure: the Stage 4 draft checks of the candidate's build, and release checks of the published subset;
- support: every published element resolves to an active source or a declared seed, approvals are recorded;
- changes: every high-impact change names an explicit decision;
- behaviour: development probes, compared with their reviewed expected answers and, for an unchanged source, with the
  same case under the base release (equivalence holds the policy version fixed).
Publication is refused on any failed check, a stale base, an existing version, an empty changeset or a missing probe
set, and writes a new version directory atomically (temporary directory + rename); earlier versions are never touched.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
import os
from pathlib import Path
import shutil
import tempfile

from ..schemas.kg_extraction.entity import TypedValue
from ..schemas.ontology.build import Check, DraftAlignmentsFile, DraftReviewFile, ProfilesFile
from ..schemas.ontology.common import RELEASE_SEED_ID
from ..schemas.ontology.ontology import OntologyDraft
from ..schemas.ontology.patterns import PatternsFile
from ..schemas.ontology.probes import (
    Answer, CaseResult, Counterexample, GateReport, Probe, ProbeFact, ProbeResult, ProbesFile,
)
from ..schemas.ontology.release import (
    Changeset, OntologyRelease, ReleaseManifest, ReleaseMappingsFile, ReleaseReviewFile, ReviewDecision, ReviewDecisionsFile,
    UpdateManifest,
)
from .draft import ALIGNMENTS_FILE, DRAFT_FILE, REVIEW_FILE as DRAFT_REVIEW_FILE, STAGES
from .elements import element_index
from .generalize import PATTERNS_FILE
from .induction.profiling import LoadedInput
from .persistence import INPUT_ID, PROFILES_FILE, load_input, write_json
from .probes import Evaluation, View, evaluate, path_key, view_of
from .update import (
    CANDIDATE_FILE, CHANGESET_FILE, DECISIONS_FILE, MANIFEST_FILE, MAPPINGS_FILE, PROBES_FILE, RELEASE_FILE,
    REVIEW_FILE, VALIDATION_FILE, Release, read_release, read_typed, run_identity,
)
from .validation import check_draft, check_release


class PublishRefused(RuntimeError):
    """Publication did not happen; nothing was written."""

    def __init__(self, message: str, report: GateReport | None = None):
        super().__init__(message)
        self.report = report


@dataclass
class CandidateSnapshot:
    path: Path
    ontology: OntologyRelease
    mappings: ReleaseMappingsFile
    review: ReleaseReviewFile
    changeset: Changeset
    manifest: UpdateManifest
    decisions: list[ReviewDecision]
    base: Release | None
    loaded: dict[str, LoadedInput]
    problems: list[str]


def read_candidate(path: Path) -> CandidateSnapshot:
    ontology = read_typed(path / CANDIDATE_FILE, OntologyRelease)
    mappings = read_typed(path / MAPPINGS_FILE, ReleaseMappingsFile)
    review = read_typed(path / REVIEW_FILE, ReleaseReviewFile)
    changeset = read_typed(path / CHANGESET_FILE, Changeset)
    manifest = read_typed(path / MANIFEST_FILE, UpdateManifest)
    decisions = read_typed(path / DECISIONS_FILE, ReviewDecisionsFile).decisions if (path / DECISIONS_FILE).exists() else []
    problems = []
    if ontology.status != "candidate":
        problems.append(f"{CANDIDATE_FILE} is {ontology.status}, not a candidate")
    revisions = {ontology.revision, mappings.revision, review.revision, changeset.candidate_revision, manifest.revision}
    if len(revisions) != 1:
        problems.append(f"the candidate files name different revisions: {sorted(revisions)}")
    if len({ontology.base_release, changeset.base_release, manifest.base_release}) != 1:
        problems.append("the candidate files name different base releases")
    if not (ontology.sources == changeset.sources == manifest.sources):
        problems.append("the candidate files list different sources")
    if review.decisions != decisions:
        problems.append(f"{REVIEW_FILE} records other decisions than {DECISIONS_FILE}")
    base = None
    if manifest.base_path is not None:
        try:
            base = read_release(Path(manifest.base_path))
        except (OSError, ValueError) as error:
            problems.append(f"base release at {manifest.base_path} cannot be read: {error}")
        else:
            if (base.ontology.release_id, base.ontology.revision) != (manifest.base_release, manifest.base_revision):
                problems.append(f"{manifest.base_path} is {base.ontology.release_id} ({base.ontology.revision}), not the base the update read")
    loaded: dict[str, LoadedInput] = {}
    for source in ontology.sources:
        if source.status != "active":
            continue
        try:
            current = load_input(f"{source.input_id}={source.path}")
        except (OSError, ValueError) as error:
            problems.append(f"source {source.input_id} cannot be read at {source.path}: {error}")
            continue
        if run_identity(current) != source.run:
            problems.append(f"source {source.input_id} at {source.path} changed since the update; run update again")
        loaded[source.input_id] = current
    return CandidateSnapshot(path, ontology, mappings, review, changeset, manifest, decisions, base, loaded, problems)


def _check(name: str, checked: int, problems: list[str], warn: bool = False) -> Check:
    return Check(name=name, status="pass" if not problems else "warn" if warn else "fail", checked=checked, problems=problems)


def structure_checks(s: CandidateSnapshot) -> list[Check]:
    build = s.path / s.manifest.build
    try:
        draft = read_typed(build / DRAFT_FILE, OntologyDraft)
        profiles = read_typed(build / STAGES["profile"] / PROFILES_FILE, ProfilesFile)
        report = check_draft(
            draft, read_typed(build / ALIGNMENTS_FILE, DraftAlignmentsFile), read_typed(build / DRAFT_REVIEW_FILE, DraftReviewFile),
            profiles, read_typed(build / STAGES["generalize"] / PATTERNS_FILE, PatternsFile),
        )
    except (OSError, ValueError) as error:
        return [_check("draft_structure", 0, [f"the build cannot be read: {error}"])]
    if draft.revision != s.ontology.revision:
        return [_check("draft_structure", 0, [f"build revision {draft.revision} is not the candidate's {s.ontology.revision}"])]
    failed = [f"{c.name}: {p}" for c in report.checks if c.status == "fail" for p in c.problems]
    checks = [_check("draft_structure", len(report.checks), failed)]
    for c in check_release(s.ontology, s.mappings, profiles):
        checks.append(c.model_copy(update={"name": f"release_{c.name}"}))
    return checks


def support_check(s: CandidateSnapshot) -> Check:
    problems = []
    active = {i.input_id for i in s.ontology.sources if i.status == "active"}
    excluded = {(m.at.input_id, m.at.record_id, m.at.path) for m in s.mappings.mappings if not m.promotable}
    entries = {e.element_id: e for e in s.review.entries}
    published = element_index(s.ontology)
    released = element_index(s.base.ontology) if s.base else {}
    for element_id, (_, element) in sorted(published.items()):
        p = element.provenance
        if not [x for x in p.sources if x.at.input_id in active] and (p.seed is None or p.seed.seed_id == RELEASE_SEED_ID):
            problems.append(f"{element_id}: no active source and no declared seed supports it")
        problems += [f"{element_id}: supported by the unresolved occurrence {x.at.record_id}" for x in p.sources if (x.at.input_id, x.at.record_id, x.at.path) in excluded]
        entry = entries.get(element_id)
        approved_before = element_id in released and "review_approved" in released[element_id][1].reasons
        if element.status == "proposed" and (entry is None or not entry.decision_ids) and not approved_before:
            problems.append(f"{element_id}: proposed, published without a recorded approval")
    problems += [f"{e.element_id}: marked published but absent" for e in s.review.entries if e.published and e.element_id not in published]
    return _check("support", len(published), problems)


def change_check(s: CandidateSnapshot) -> Check:
    open_ = [c for c in s.changeset.changes if not c.resolved]
    problems = [f"{c.change_id}: {c.impact}-impact {c.kind} of {c.element_id} needs an explicit decision" for c in open_]
    return _check("changes", len(s.changeset.changes), problems)


# --- behaviour --------------------------------------------------------------------------------------------------

def _ids(answer: Answer | None) -> set[str]:
    if answer is None:
        return set()
    return {x for p in answer.paths for r in p.requires for x in (r.concept, r.role) if x} | {g.property for p in answer.paths for g in p.guards if g.property}


def normalize(answer: Answer, view: View) -> Answer:
    """Expected answers name the IDs a reviewer saw; a merge redirects them."""
    data = answer.model_dump(mode="json")
    for path in data["paths"]:
        for r in path["requires"]:
            r["concept"] = view.resolve(r["concept"]) if r.get("concept") else r.get("concept")
            r["role"] = view.resolve(r["role"]) if r.get("role") else r.get("role")
        for g in path["guards"]:
            g["property"] = view.resolve(g["property"]) if g.get("property") else g.get("property")
    normalized = Answer.model_validate(data)
    normalized.paths.sort(key=lambda p: (p.scope or "", path_key(p)))
    return normalized


def same(a: Answer, b: Answer) -> bool:
    return sorted(map(path_key, a.paths)) == sorted(map(path_key, b.paths)) and a.inconsistent == b.inconsistent


def collapsed(probe: Probe, view: View) -> list[str]:
    """IDs a reviewed answer tells apart that the view merges: a merge erasing a distinction the policy makes."""
    groups: dict[str, set[str]] = defaultdict(set)
    for case in probe.vary.cases:
        for x in _ids(case.expected):
            groups[view.resolve(x)].add(x)
    return [f"{sorted(xs)} all resolve to {target}" for target, xs in sorted(groups.items()) if len(xs) > 1]


def facts_of(probe: Probe, value: TypedValue | None, drop: set[str] | None = None) -> dict[str, TypedValue | None]:
    facts = {f.property_id: f.value for f in probe.facts if f.property_id not in (drop or set())}
    facts[probe.vary.property_id] = value
    return facts


def _status(e: Evaluation) -> str | None:
    return "untested" if e.unsupported else "unresolved" if e.unresolved else None


def evaluate_probe(
    probe: Probe, kg: LoadedInput, candidate: View, base: View | None, approved_drift: bool, changes: Changeset,
) -> ProbeResult:
    collapse = collapsed(probe, candidate)
    reads: set[str] = set()
    cases: list[CaseResult] = []
    evaluations: dict[str, tuple[Evaluation, Evaluation | None]] = {}
    for case in probe.vary.cases:
        facts = facts_of(probe, case.value)
        actual = evaluate(kg, candidate, probe.question, facts)
        prior = evaluate(kg, base, probe.question, facts) if base else None
        reads |= actual.reads | _ids(case.expected)
        evaluations[case.case_id] = (actual, prior)
        notes = sorted(set(actual.unsupported + actual.unresolved))
        blocked = _status(actual)
        base_answer = prior.answer if prior and not _status(prior) else None
        if blocked:
            status, cls = blocked, "unsupported" if blocked == "untested" else "unresolved"
        elif case.expected is not None:
            expected = normalize(case.expected, candidate)
            before = normalize(case.expected, base) if base else None
            if collapse:
                status, cls = "fail", "invalid_change"
                notes += [f"a merge erases a distinction the expected answer makes: {c}" for c in collapse]
            elif same(actual.answer, expected):
                status, cls = "pass", "corrects_baseline" if base_answer and before and not same(base_answer, before) else "matches_expected"
            else:
                status = "fail"
                cls = "known_defect" if base_answer and same(base_answer, actual.answer) else "regression" if base_answer and before and same(base_answer, before) else "invalid_change"
        elif base_answer is not None:
            status, cls = ("pass", "equivalent") if same(actual.answer, base_answer) else ("pass", "approved_drift") if approved_drift else ("fail", "drift")
        else:
            status, cls = "untested", "no_expectation"
        cases.append(CaseResult(case_id=case.case_id, status=status, classification=cls, actual=actual.answer, base=base_answer, notes=notes))  # type: ignore[arg-type]
    statuses = {c.status for c in cases}
    overall = "fail" if "fail" in statuses else "unresolved" if "unresolved" in statuses else "untested" if "untested" in statuses else "pass"
    notes = []
    varied = candidate.resolve(probe.vary.property_id)
    outcomes = {g.outcome for c in cases if c.actual for p in c.actual.paths for g in p.guards if g.property == varied}
    if overall == "pass" and outcomes != {"true", "false", "unknown"}:
        notes.append(f"the paired cases make guards on {varied} only {sorted(outcomes) or 'nothing'}, not true, false and unknown")
    counterexample = None
    if overall == "fail":
        counterexample = minimal_counterexample(probe, kg, candidate, base, cases, evaluations, changes, reads)
    return ProbeResult(
        probe_id=probe.probe_id, input_id=probe.input_id, required=probe.required, status=overall, mode="evaluated",  # type: ignore[arg-type]
        compared_with_base=base is not None, cases=cases, reads=sorted(reads), counterexample=counterexample, notes=notes,
    )


def minimal_counterexample(
    probe: Probe, kg: LoadedInput, candidate: View, base: View | None, cases: list[CaseResult],
    evaluations: dict[str, tuple[Evaluation, Evaluation | None]], changes: Changeset, reads: set[str],
) -> Counterexample:
    """The failing case with the fewest known facts; a drift is shrunk further by dropping fixed facts one at a time
    while the base and candidate answers still differ (bounded by the number of facts)."""
    failing = [c for c in cases if c.status == "fail"]
    by_id = {c.case_id: c for c in probe.vary.cases}
    known = lambda c: sum(f.value is not None for f in probe.facts) + (by_id[c.case_id].value is not None)  # noqa: E731
    chosen = min(failing, key=lambda c: (known(c), c.case_id))
    case = by_id[chosen.case_id]
    actual, prior = evaluations[case.case_id]
    dropped: set[str] = set()
    if case.expected is None and base is not None:
        for fact in probe.facts:
            trial = facts_of(probe, case.value, dropped | {fact.property_id})
            a, b = evaluate(kg, candidate, probe.question, trial), evaluate(kg, base, probe.question, trial)
            if not _status(a) and not _status(b) and not same(a.answer, b.answer):
                dropped.add(fact.property_id)
                actual, prior = a, b
    reference = normalize(case.expected, candidate) if case.expected is not None else prior.answer if prior else Answer(paths=[])
    produced = {path_key(p): p for p in actual.answer.paths}
    wanted = {path_key(p): p for p in reference.paths}
    extra = [produced[k] for k in sorted(set(produced) - set(wanted))]
    missing = [wanted[k] for k in sorted(set(wanted) - set(produced))]
    sources = sorted({(r.input_id, r.record_id): r for p in extra for r in actual.sources.get(path_key(p), [])}.values(), key=lambda r: r.record_id)
    if not sources:
        sources = sorted({(r.input_id, r.record_id): r for refs in actual.sources.values() for r in refs}.values(), key=lambda r: r.record_id)
    records = {(r.input_id, r.record_id) for r in sources}
    involved = sorted({
        x for c in changes.changes
        if c.element_id in reads or any((o.input_id, o.record_id) in records for o in [*c.revoked, *c.added, *c.affected_mappings])
        for x in [c.change_id, *c.decision_ids]
    })
    facts = [ProbeFact(property_id=f.property_id, value=f.value) for f in probe.facts if f.property_id not in dropped]
    facts.append(ProbeFact(property_id=probe.vary.property_id, value=case.value))
    detail = "; ".join(chosen.notes) if chosen.notes else f"{len(missing)} expected path(s) not produced, {len(extra)} unexpected"
    return Counterexample(
        probe_id=probe.probe_id, case_id=case.case_id, facts=facts, classification=chosen.classification,
        expected=missing, actual=extra, message=f"{chosen.classification} in case {case.case_id}: {detail}", sources=sources, changes=involved,
    )


def behavior(s: CandidateSnapshot, probes: ProbesFile | None, full: bool) -> tuple[Check, str, str, list[ProbeResult]]:
    requirement = next(r for r in s.changeset.requirements if r.check == "behavior")
    if probes is None:
        return _check("behavior", 0, ["no probe set given: behavioural validation is required before publication"]), "full", "missing", []
    scope = "full" if full or requirement.scope == "full" else "affected"
    reason = "--full requested" if full and requirement.scope != "full" else requirement.reason
    candidate = view_of("candidate", s.ontology, s.mappings)
    base = view_of(f"release {s.base.ontology.release_id}", s.base.ontology, s.base.mappings) if s.base else None
    recorded: dict[str, ProbeResult] = {}
    if scope == "affected" and s.base and s.base.validation and s.base.probes:
        before = {p.probe_id: p for p in s.base.probes.probes}
        recorded = {r.probe_id: r for r in s.base.validation.probes if r.probe_id in before}
        recorded = {i: r for i, r in recorded.items() if any(p.probe_id == i and p == before[i] for p in probes.probes)}
    drift = {d.probe_id for d in s.decisions if d.action == "accept_drift"}
    problems = [f"accept_drift names unknown probe {p}" for p in sorted(drift - {p.probe_id for p in probes.probes})]
    # A probe consumes mapping targets, edges and axioms: each of those changes shows up in `changed_elements`.
    affected = set(s.changeset.changed_elements)
    sources = {i.input_id: i for i in s.ontology.sources}
    results = []
    for probe in probes.probes:
        source = sources.get(probe.input_id)
        prior = recorded.get(probe.probe_id)
        if source is None or source.status != "active" or probe.input_id not in s.loaded:
            results.append(ProbeResult(
                probe_id=probe.probe_id, input_id=probe.input_id, required=probe.required, status="untested", mode="evaluated",
                compared_with_base=False, cases=[CaseResult(case_id=c.case_id, status="untested", classification="input_inactive") for c in probe.vary.cases],
                notes=[f"source {probe.input_id} is not an active, readable source of this candidate"],
            ))
        elif prior and prior.status == "pass" and source.change == "unchanged" and not (set(prior.reads) & affected):
            results.append(prior.model_copy(update={"mode": "carried_forward"}))
        else:
            comparable = base if source.change == "unchanged" else None  # equivalence holds the policy version fixed
            results.append(evaluate_probe(probe, s.loaded[probe.input_id], candidate, comparable, probe.probe_id in drift, s.changeset))
    for r in results:
        if r.status != "pass" and r.required:
            where = f" (counterexample: {r.counterexample.message})" if r.counterexample else ""
            problems.append(f"probe {r.probe_id}: {r.status}{where}")
    warnings = [f"probe {r.probe_id}: {n}" for r in results for n in r.notes] + [f"optional probe {r.probe_id}: {r.status}" for r in results if r.status != "pass" and not r.required]
    check = _check("behavior", len(results), problems) if problems else _check("behavior", len(results), warnings, warn=True)
    return check, scope, reason, results


def check(s: CandidateSnapshot, probes: ProbesFile | None, full: bool = False) -> GateReport:
    checks = [_check("consistency", 1, s.problems), *structure_checks(s), support_check(s), change_check(s)]
    behaviour, scope, reason, results = behavior(s, probes, full)
    checks.append(behaviour)
    reconsider = sorted({c.change_id for c in s.changeset.changes if not c.resolved} | {
        x for r in results if r.counterexample for x in r.counterexample.changes
    })
    return GateReport(
        revision=s.ontology.revision, base_release=s.ontology.base_release,
        probe_set=f"{probes.probe_set_id}@{probes.probe_set_version}" if probes else None,
        status="blocked" if any(c.status == "fail" for c in checks) else "publishable", checks=checks,
        behavior_scope=scope, behavior_reason=reason, probes=results, reconsider=reconsider,  # type: ignore[arg-type]
    )


# --- publication ------------------------------------------------------------------------------------------------

def release_head(root: Path) -> str | None:
    """The latest release under ROOT: the one no other release names as its base. History must be one chain."""
    if not root.exists():
        return None
    manifests = []
    for child in sorted(root.iterdir()):
        if child.is_dir() and not child.name.startswith(".") and (child / MANIFEST_FILE).exists():
            manifest = read_typed(child / MANIFEST_FILE, ReleaseManifest)
            if manifest.release_id != child.name:
                raise ValueError(f"{child}: holds release {manifest.release_id}")
            manifests.append(manifest)
    bases = {m.base_release for m in manifests}
    heads = [m.release_id for m in manifests if m.release_id not in bases]
    if len(heads) > 1 or manifests and not heads:
        raise ValueError(f"{root}: release history is not a single chain (heads {heads})")
    return heads[0] if heads else None


@dataclass
class Published:
    path: Path
    report: GateReport
    manifest: ReleaseManifest


def publish(candidate: Path, probes_path: Path | None, root: Path, release_id: str, command: list[str]) -> Published:
    if not INPUT_ID.fullmatch(release_id):
        raise PublishRefused(f"release ID {release_id!r} must match {INPUT_ID.pattern}")
    target = root / release_id
    if target.exists():
        raise PublishRefused(f"{target} already exists; a release is never overwritten")
    s = read_candidate(candidate)
    head = release_head(root)
    if s.manifest.base_release != head:
        raise PublishRefused(f"stale base: the candidate was built on {s.manifest.base_release or 'nothing (cold start)'}, "
                             f"but the latest release in {root} is {head or 'none'}; run update again on {head}")
    if head is not None and Path(s.manifest.base_path or "").resolve() != (root / head).resolve():
        raise PublishRefused(f"the candidate's base was read from {s.manifest.base_path}, not from {root / head}")
    if s.base is not None and not s.changeset.changes:
        raise PublishRefused(f"no change against release {head}: nothing to publish, no new version is created")
    probes = read_typed(probes_path, ProbesFile) if probes_path is not None else None
    report = check(s, probes)
    if report.status != "publishable":
        raise PublishRefused(f"candidate {candidate} is blocked; the previous release stays current", report)
    migrations = [m if m.release is not None else m.model_copy(update={"release": release_id}) for m in s.ontology.migrations]
    ontology = OntologyRelease.model_validate({**s.ontology.model_dump(mode="json"), "status": "released", "release_id": release_id,
                                               "migrations": [m.model_dump(mode="json") for m in migrations]})
    mappings = s.mappings.model_copy(update={"release_id": release_id})
    outputs = [RELEASE_FILE, MAPPINGS_FILE, REVIEW_FILE, CHANGESET_FILE, VALIDATION_FILE, PROBES_FILE]
    decisions = read_typed(candidate / DECISIONS_FILE, ReviewDecisionsFile) if (candidate / DECISIONS_FILE).exists() else None
    counts = {f"published:{k}": len(getattr(ontology, k)) for k in ("concepts", "properties", "predicates", "hierarchy", "enumerations", "constraints")}
    counts |= {"changes": len(s.changeset.changes), "probes": len(report.probes), "probes_passed": sum(r.status == "pass" for r in report.probes)}
    manifest = ReleaseManifest(
        release_id=release_id, created_at=datetime.now(UTC).isoformat(timespec="seconds"), command=command,
        base_release=head, revision=ontology.revision, vocabulary_version=ontology.vocabulary_version, candidate=str(candidate),
        sources=ontology.sources, probe_set=report.probe_set or "", decisions=s.manifest.decisions,
        outputs=[*outputs, *([DECISIONS_FILE] if decisions else []), MANIFEST_FILE], counts=dict(sorted(counts.items())),
    )
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{release_id}.", dir=root))
    try:
        files = {RELEASE_FILE: ontology, MAPPINGS_FILE: mappings, REVIEW_FILE: s.review, CHANGESET_FILE: s.changeset,
                 VALIDATION_FILE: report, PROBES_FILE: probes, MANIFEST_FILE: manifest}
        if decisions is not None:
            files[DECISIONS_FILE] = decisions
        for name, model in files.items():
            write_json(staging / name, model)  # type: ignore[arg-type]
        if target.exists():
            raise PublishRefused(f"{target} appeared during publication; a release is never overwritten")
        os.rename(staging, target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return Published(target, report, manifest)

