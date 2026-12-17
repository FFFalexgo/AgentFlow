"""Stage 5 update: an explicit base release + added/changed/retired sources + reviewer decisions -> a candidate.

    OUT/seed.json        the seed derived from the base release (with --base): IDs, labels, aliases, member candidates,
                         reviewed broader edges, with merge/split/retire decisions applied
    OUT/decisions.json   a copy of the decisions applied, if any
    OUT/build/           the Stage 4 build over every active source (profile, align, generalize, draft)
    OUT/candidate.json   ontology-release/1.0, status candidate: the publishable subset
    OUT/mappings.json    occurrence -> published element; anything else deferred or excluded
    OUT/review.json      every element's publication outcome, with the decisions applied
    OUT/changeset.json   typed changes against the base, dependencies and validation requirements
    OUT/manifest.json    inventory, base, revision, counts

Every active source goes through one Stage 4 build that sees the same base revision, so new-to-existing and
new-to-new proposals reconcile together. A source missing from the inputs is carried forward from the base inventory
(its run identity re-checked), never deleted: only `--retire` removes one. Nothing here reads probes or answers.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
import shutil
from typing import Any

from pydantic import BaseModel

from ..schemas.ontology.alignment import ScopedAlias, SeedFile, SeedInfo, SeedTerm, VocabularyFile
from ..schemas.ontology.build import DraftMapping
from ..schemas.ontology.common import RELEASE_SEED_ID
from ..schemas.ontology.ontology import OntologyDraft, Provenance
from ..schemas.ontology.patterns import PatternsFile
from ..schemas.ontology.probes import GateReport, ProbesFile
from ..schemas.ontology.release import (
    ELEMENT_LISTS, Changeset, Identity, InventoryEntry, MigrationRecord, OntologyRelease, PublicationEntry,
    ReleaseElementKind, ReleaseManifest, ReleaseMappingsFile, ReleaseReviewFile, ReviewDecision, ReviewDecisionsFile,
    RunRef, UpdateManifest,
)
from .align import VOCABULARY_FILE
from .draft import BuildResult, run_build
from .elements import element_index, references
from .generalize import PATTERNS_FILE
from .induction.adjudication import Sender
from .induction.profiling import InsufficientInput, LoadedInput
from .persistence import load_input, read_artifact, read_seed, write_json

SEED_FILE = "seed.json"
DECISIONS_FILE = "decisions.json"
BUILD_DIR = "build"
CANDIDATE_FILE = "candidate.json"
RELEASE_FILE = "ontology.json"
MAPPINGS_FILE = "mappings.json"
REVIEW_FILE = "review.json"
CHANGESET_FILE = "changeset.json"
MANIFEST_FILE = "manifest.json"
VALIDATION_FILE = "validation.json"
PROBES_FILE = "probes.json"
TERM_KIND = {("concept", "class"): "type", ("concept", "role"): "role", ("property", None): "property",
             ("predicate", "relation"): "relation", ("predicate", "event"): "event_type"}
IDENTITY_DECISIONS = ("merge", "split", "retire")


def read_typed(path: Path, model: type[BaseModel]) -> Any:
    artifact = read_artifact(path)
    if not isinstance(artifact, model):
        raise ValueError(f"{path}: expected {model.__name__}, found {type(artifact).__name__}")
    return artifact


@dataclass
class Release:
    """A published version directory, read once."""

    path: Path
    ontology: OntologyRelease
    mappings: ReleaseMappingsFile
    manifest: ReleaseManifest
    validation: GateReport | None
    probes: ProbesFile | None


def read_release(path: Path) -> Release:
    ontology = read_typed(path / RELEASE_FILE, OntologyRelease)
    mappings = read_typed(path / MAPPINGS_FILE, ReleaseMappingsFile)
    manifest = read_typed(path / MANIFEST_FILE, ReleaseManifest)
    if ontology.status != "released" or not (ontology.release_id == mappings.release_id == manifest.release_id):
        raise ValueError(f"{path}: not a consistent released version (status {ontology.status}, release IDs differ)")
    if not (ontology.revision == mappings.revision == manifest.revision):
        raise ValueError(f"{path}: revisions of ontology, mappings and manifest differ")
    validation = read_typed(path / VALIDATION_FILE, GateReport) if (path / VALIDATION_FILE).exists() else None
    probes = read_typed(path / PROBES_FILE, ProbesFile) if (path / PROBES_FILE).exists() else None
    return Release(path, ontology, mappings, manifest, validation, probes)


def read_decisions(path: Path) -> ReviewDecisionsFile:
    return read_typed(path, ReviewDecisionsFile)


# --- sources -----------------------------------------------------------------------------------------------------

def run_identity(loaded: LoadedInput) -> RunRef:
    m, source = loaded.manifest, loaded.manifest.source
    return RunRef(
        source_sha256=source.sha256 if source else None, source_path=source.path if source else None,
        declared_policy_id=source.declared_policy_id if source else None, declared_version=source.declared_version if source else None,
        started_at=m.started_at, model=m.model, code_version=m.code_version,
    )


def plan_sources(inputs: list[str], base: Release | None, retire: list[str]) -> tuple[list[InventoryEntry], list[str]]:
    """The inventory of this update and the `ID=PATH` specs of every active source. Loads (and so validates) each."""
    named = [load_input(spec) for spec in inputs]
    ids = Counter(i.input_id for i in named)
    if duplicated := sorted(i for i, n in ids.items() if n > 1):
        raise InsufficientInput(f"input identities must be unique: {duplicated}")
    prior = {s.input_id: s for s in base.ontology.sources} if base else {}
    active = {i for i, s in prior.items() if s.status == "active"}
    if unknown := sorted(set(retire) - active):
        raise ValueError(f"--retire names sources that are not active in the base release: {unknown}")
    if both := sorted(set(retire) & set(ids)):
        raise ValueError(f"a source cannot be both an input and retired: {both}")
    entries: list[InventoryEntry] = []
    for loaded in named:
        run = run_identity(loaded)
        old = prior.get(loaded.input_id)
        change = "added" if old is None or old.status == "retired" else "unchanged" if old.run == run else "changed"
        entries.append(InventoryEntry(input_id=loaded.input_id, path=loaded.path, run=run, status="active", change=change, named=True))  # type: ignore[arg-type]
    for input_id in sorted(active - set(ids) - set(retire)):
        old = prior[input_id]
        try:
            loaded = load_input(f"{input_id}={old.path}")
        except (OSError, ValueError) as error:
            raise ValueError(f"source {input_id} of the base release cannot be read at {old.path}: {error}; "
                             f"pass it with --input {input_id}=DIR or retire it with --retire {input_id}") from error
        if run_identity(loaded) != old.run:
            raise ValueError(f"source {input_id} at {old.path} is not the run the base release used; declare the change "
                             f"with --input {input_id}={old.path}")
        entries.append(old.model_copy(update={"change": "unchanged", "named": False}))
    for input_id in sorted(retire):
        entries.append(prior[input_id].model_copy(update={"status": "retired", "change": "retired", "named": False}))
    entries += [s for i, s in sorted(prior.items()) if s.status == "retired" and i not in ids]
    entries.sort(key=lambda e: e.input_id)
    return entries, [f"{e.input_id}={e.path}" for e in entries if e.status == "active"]


# --- decisions and the derived seed -----------------------------------------------------------------------------

def _by_action(decisions: list[ReviewDecision]) -> dict[str, dict[str, ReviewDecision]]:
    out: dict[str, dict[str, ReviewDecision]] = defaultdict(dict)
    for d in decisions:
        key = d.element_id or d.probe_id or ""
        if key in out[d.action]:
            raise ValueError(f"two {d.action} decisions name {key}")
        out[d.action][key] = d
    return out


def check_identity_decisions(decisions: list[ReviewDecision], base: OntologyRelease | None) -> None:
    """merge, split, retire and redefine change a released element: they need a base release that publishes it."""
    actions = _by_action(decisions)
    changing = [d for d in decisions if d.action in (*IDENTITY_DECISIONS, "redefine")]
    if changing and base is None:
        raise ValueError(f"{changing[0].decision_id}: {changing[0].action} changes a released element; give --base")
    if base is None:
        return
    published = element_index(base)
    members = {i.element_id: set(i.members) for i in base.identities}
    touched: Counter[str] = Counter()
    for d in changing:
        element = published.get(d.element_id)  # type: ignore[arg-type]
        if element is None:
            raise ValueError(f"{d.decision_id}: {d.element_id} is not published in base release {base.release_id}")
        touched[d.element_id] += d.action in IDENTITY_DECISIONS  # type: ignore[index]
        kind, value = element
        if d.action == "redefine" and kind != "concept":
            raise ValueError(f"{d.decision_id}: only a concept has a definition")
        if d.action == "merge":
            into = published.get(d.into)  # type: ignore[arg-type]
            if into is None or into[0] != kind or kind not in ("concept", "property", "predicate") or getattr(into[1], "kind", None) != getattr(value, "kind", None):
                raise ValueError(f"{d.decision_id}: {d.element_id} can only merge into a published element of the same kind")
            if d.into in actions["merge"] or d.into in actions["retire"]:
                raise ValueError(f"{d.decision_id}: {d.into} is itself merged or retired")
        if d.action == "split":
            assert d.split is not None
            moved = set(d.split.members)
            own = members.get(d.element_id, set())  # type: ignore[arg-type]
            if kind not in ("concept", "property", "predicate") or not moved < own:
                raise ValueError(f"{d.decision_id}: a split moves some, not all, member candidates of {d.element_id}")
            if d.element_id.startswith("term:") and d.element_id[5:] in moved:  # type: ignore[union-attr]
                raise ValueError(f"{d.decision_id}: the candidate {d.element_id[5:]} names {d.element_id} and stays with it")  # type: ignore[index]
            if d.split.element_id in published or d.split.element_id.startswith("term:") and d.split.element_id[5:] not in moved:
                raise ValueError(f"{d.decision_id}: {d.split.element_id} exists, or is an induced-style ID not naming a moved candidate")
    if many := sorted(i for i, n in touched.items() if n > 1):
        raise ValueError(f"an element takes at most one merge, split or retire decision: {many}")


def check_candidate_decisions(decisions: list[ReviewDecision], draft: OntologyDraft) -> None:
    """approve, reject and promote decide on elements of this candidate's draft."""
    elements = element_index(draft)
    _by_action(decisions)
    for d in decisions:
        if d.action not in ("approve", "reject", "promote"):
            continue
        found = elements.get(d.element_id)  # type: ignore[arg-type]
        if found is None:
            raise ValueError(f"{d.decision_id}: {d.element_id} is not an element of draft {draft.revision} (deferred or rejected ones are only in its review)")
        kind, element = found
        if d.action == "approve" and kind == "constraint" and element.level == "observed_pattern":
            raise ValueError(f"{d.decision_id}: an observed pattern counts the rule corpus; it is never approved into a release")
        if d.action == "promote" and not (kind == "constraint" and element.level == "local_policy_constraint"):
            raise ValueError(f"{d.decision_id}: only a local policy constraint can be promoted to an axiom")


def derive_seed(base: OntologyRelease, decisions: list[ReviewDecision]) -> SeedFile:
    """The base release as an explicit seed: stable IDs through member candidate IDs, reviewed broader edges."""
    actions = _by_action(decisions)
    merges = {k: d.into for k, d in actions["merge"].items()}
    members = {i.element_id: set(i.members) for i in base.identities}
    rows: dict[str, dict[str, Any]] = {}
    for kind in ("concept", "property", "predicate"):
        name, field = ELEMENT_LISTS[kind]  # type: ignore[index]
        for element in getattr(base, name):
            element_id = getattr(element, field)
            rows[element_id] = {
                "kind": TERM_KIND[kind, getattr(element, "kind", None)], "label": element.label,
                "aliases": {a.text for a in getattr(element, "aliases", [])}, "definition": getattr(element, "definition", None),
                "members": set(members.get(element_id, ())),
            }
    for source, into in merges.items():
        rows[into]["members"] |= rows[source]["members"]
        rows[into]["aliases"] |= {rows[source]["label"], *rows[source]["aliases"]} - {rows[into]["label"]}
    for element_id, d in actions["split"].items():
        assert d.split is not None
        moved = set(d.split.members)
        keys = {m.split(":", 1)[1] for m in moved}
        rows[element_id]["members"] -= moved
        rows[element_id]["aliases"] = {a for a in rows[element_id]["aliases"] if "_".join(a.casefold().split()) not in keys}
        rows[d.split.element_id] = {"kind": rows[element_id]["kind"], "label": d.split.label, "aliases": set(), "definition": None, "members": moved}
    for gone in [*merges, *actions["retire"]]:
        rows.pop(gone)
    broader: dict[str, set[str]] = defaultdict(set)
    for e in base.hierarchy:
        child, parent = merges.get(e.child, e.child), merges.get(e.parent, e.parent)
        if e.relation in ("subclass_of", "subproperty_of") and child in rows and parent in rows and child != parent and rows[child]["kind"] == rows[parent]["kind"]:
            broader[child].add(parent)
    terms = []
    for term_id, row in sorted(rows.items()):
        owners = {m.split(":", 1)[1].rsplit(".", 1)[0] for m in row["members"]} if row["kind"] == "property" else set()
        terms.append(SeedTerm(
            term_id=term_id, kind=row["kind"], label=row["label"], aliases=[ScopedAlias(text=a) for a in sorted(row["aliases"])],
            definition=row["definition"], owner_type=next(iter(owners)) if len(owners) == 1 and "_" not in owners else None,
            explicit_ids=sorted(row["members"]), broader=sorted(broader[term_id]),
        ))
    return SeedFile(seed_id=RELEASE_SEED_ID, seed_version=base.release_id or "", terms=terms)


# --- the candidate ----------------------------------------------------------------------------------------------

def release_provenance(provenance: Provenance, base_element: Any | None) -> Provenance | None:
    """The derived release seed is never provenance: keep the declared seed the base element had, if any. None when
    nothing but the release seed supports the element (its support is lost)."""
    seed = provenance.seed
    if seed is not None and seed.seed_id == RELEASE_SEED_ID:
        prior = base_element.provenance.seed if base_element is not None else None
        seed = prior if prior is not None and prior.seed_id != RELEASE_SEED_ID else None
    if not provenance.sources and seed is None:
        return None
    basis = [b for b in provenance.basis if b != "seed" or seed is not None]
    if seed is not None and "seed" not in basis:
        basis.insert(0, "seed")
    return Provenance(basis=basis or ["source_occurrence"], sources=provenance.sources, seed=seed, derived_from=provenance.derived_from)


@dataclass
class Candidate:
    ontology: OntologyRelease
    mappings: ReleaseMappingsFile
    review: ReleaseReviewFile


def compile_candidate(
    build: BuildResult, vocabulary: VocabularyFile, base: OntologyRelease | None, decisions: list[ReviewDecision],
    sources: list[InventoryEntry], seed: SeedInfo | None,
) -> Candidate:
    actions = _by_action(decisions)
    prior = element_index(base) if base else {}
    migrations = list(base.migrations) if base else []
    for d in decisions:
        if d.action in IDENTITY_DECISIONS:
            migrations.append(MigrationRecord(
                kind=d.action, element_id=d.element_id, into=d.into or (d.split.element_id if d.split else None),  # type: ignore[arg-type]
                members=sorted(d.split.members) if d.split else [], decision_id=d.decision_id,
            ))
    gone = {m.element_id: m for m in migrations if m.kind in ("merge", "retire")}
    held: dict[str, tuple[list[str], list[str]]] = {}
    published: dict[str, tuple[ReleaseElementKind, Any]] = {}
    why: dict[str, tuple[list[str], list[str]]] = {}
    for element_id, (kind, element) in sorted(element_index(build.draft).items()):
        if element_id in gone:
            held[element_id] = (["merged" if gone[element_id].kind == "merge" else "retired"], [gone[element_id].decision_id])
            continue
        if reject := actions["reject"].get(element_id):
            held[element_id] = (["review_rejected"], [reject.decision_id])
            continue
        if kind == "constraint" and element.level == "observed_pattern":
            held[element_id] = (["observed_only"], [])
            continue
        approve = actions["approve"].get(element_id)
        if element.status != "accepted" and approve is None:
            held[element_id] = (["not_reviewed"], [])
            continue
        base_element = prior.get(element_id, (None, None))[1]
        provenance = release_provenance(element.provenance, base_element)
        if provenance is None:
            held[element_id] = (["no_support"], [])
            continue
        status, reasons = element.status, list(element.reasons)
        if base is not None:
            # Stage 2 links to the release-derived seed are identity bookkeeping (kept in `identities`), not evidence
            known = set(base_element.provenance.derived_from) if base_element is not None else set()
            provenance = provenance.model_copy(update={"derived_from": [x for x in provenance.derived_from if "|seed:" not in x or x in known]})
        if element.provenance.seed and element.provenance.seed.seed_id == RELEASE_SEED_ID:
            # reached through the release seed: the released element's review stands
            if base_element is not None:
                status, reasons = base_element.status, list(base_element.reasons)
            else:
                reasons = [r for r in reasons if r != "seed"] or ["review_approved"]  # a split's new term: a review decision
        decided = [approve.decision_id] if approve else []
        if approve and status != "accepted" and "review_approved" not in reasons:
            reasons.append("review_approved")
        update: dict[str, Any] = {"status": status, "reasons": reasons, "provenance": provenance.model_dump(mode="json")}
        if promote := actions["promote"].get(element_id):
            update |= {"level": "ontology_axiom", "justification": "review_decision", "scope": None, "reasons": [*reasons, "review_promoted"]}
            decided.append(promote.decision_id)
        published[element_id] = (kind, type(element).model_validate({**element.model_dump(mode="json"), **update}))
        why[element_id] = (["review_approved" if "review_approved" in reasons and status != "accepted" else "accepted"], decided)
    for _ in range(len(published) + 1):  # dependency closure: each round removes at least one element or stops
        missing = sorted(i for i, (k, e) in published.items() if references(k, e) - set(published))
        if not missing:
            break
        for element_id in missing:
            published.pop(element_id)
            held[element_id] = (["dependency_not_published"], why.pop(element_id)[1])
    lists: dict[str, list[Any]] = {name: [] for name, _ in ELEMENT_LISTS.values()}
    for element_id, (kind, element) in sorted(published.items()):
        lists[ELEMENT_LISTS[kind][0]].append(element)
    terms = {t.term_id: t for t in vocabulary.terms}
    identities = [
        Identity(element_id=i, members=list(terms[i].members)) for i, (k, _) in sorted(published.items())
        if k in ("concept", "property", "predicate") and i in terms
    ]
    ontology = OntologyRelease(
        status="candidate", base_release=base.release_id if base else None, revision=build.draft.revision,
        vocabulary_version=build.draft.vocabulary_version, seed=seed, sources=sources, identities=identities,
        migrations=sorted(migrations, key=lambda m: (m.release or "~", m.decision_id)), **lists,
    )
    mappings = []
    for m in build.alignments.mappings:
        target = m.target if m.target is not None and m.target.element_id in published else None
        review = "excluded" if not m.promotable else m.review if target is not None else "deferred"
        mappings.append(DraftMapping.model_validate({**m.model_dump(mode="json", exclude={"target"}), "target": target.model_dump() if target else None, "review": review}))
    entries = []
    for r in build.review.entries:
        if r.element_id in published:
            reasons, decided = why[r.element_id]
        elif r.element_id in held:
            reasons, decided = held[r.element_id]
        else:
            reasons, decided = ["draft_deferred" if r.outcome == "deferred" else "draft_rejected"], []
        entries.append(PublicationEntry(
            element_id=r.element_id, element_kind=r.element_kind, draft_outcome=r.outcome, published=r.element_id in published,
            reasons=reasons, decision_ids=decided, message=r.message,  # type: ignore[arg-type]
        ))
    return Candidate(
        ontology,
        ReleaseMappingsFile(revision=build.draft.revision, vocabulary_version=build.draft.vocabulary_version, mappings=mappings),
        ReleaseReviewFile(revision=build.draft.revision, decisions=decisions, entries=sorted(entries, key=lambda e: e.element_id)),
    )


@dataclass
class UpdateResult:
    build: BuildResult
    candidate: Candidate
    changeset: Changeset
    manifest: UpdateManifest


def run_update(
    inputs: list[str], out: Path, command: list[str], *, base: Path | None = None, retire: list[str] | None = None,
    decisions: Path | None = None, seed: Path | None = None, send: Sender | None = None, replay: Path | None = None,
    workers: int = 1, max_calls: int = 100, generalize: bool = True,
) -> UpdateResult:
    """Write a candidate into a new directory OUT. Everything is checked before OUT is created; a failure removes it."""
    from .changes import diff

    if out.exists():
        raise FileExistsError(f"{out} already exists; choose a new output directory")
    if base is not None and seed is not None:
        raise ValueError("--seed starts a cold start; an update's only seed is its base release")
    base_release = read_release(base) if base is not None else None
    user_seed = read_seed(seed) if seed is not None else None
    if user_seed is not None and user_seed.seed_id == RELEASE_SEED_ID:
        raise ValueError(f"seed ID {RELEASE_SEED_ID!r} is reserved for the seed an update derives from its base release")
    decision_file = read_decisions(decisions) if decisions is not None else None
    chosen = decision_file.decisions if decision_file else []
    check_identity_decisions(chosen, base_release.ontology if base_release else None)
    if not inputs and base_release is None:
        raise ValueError("a cold start needs at least one --input")
    sources, specs = plan_sources(inputs, base_release, retire or [])
    if not specs:
        raise ValueError("no active source is left; a release needs at least one")
    out.mkdir(parents=True)
    try:
        seed_path = seed
        if base_release is not None:
            derived = derive_seed(base_release.ontology, chosen)
            write_json(out / SEED_FILE, derived)
            seed_path = out / SEED_FILE
        if decision_file is not None:
            write_json(out / DECISIONS_FILE, decision_file)
        build = run_build(
            specs, out / BUILD_DIR, command, seed=seed_path, send=send, replay=replay, workers=workers, max_calls=max_calls,
            generalize=generalize,
        )
        check_candidate_decisions(chosen, build.draft)
        vocabulary = read_typed(out / BUILD_DIR / "align" / VOCABULARY_FILE, VocabularyFile)
        patterns = read_typed(out / BUILD_DIR / "generalize" / PATTERNS_FILE, PatternsFile)
        declared = SeedInfo(seed_id=user_seed.seed_id, seed_version=user_seed.seed_version, terms=len(user_seed.terms)) if user_seed else (
            base_release.ontology.seed if base_release else None
        )
        candidate = compile_candidate(build, vocabulary, base_release.ontology if base_release else None, chosen, sources, declared)
        changeset = diff(base_release, candidate, chosen, patterns)
        counts: Counter[str] = Counter()
        for name, _ in ELEMENT_LISTS.values():
            counts[f"published:{name}"] = len(getattr(candidate.ontology, name))
        for entry in candidate.review.entries:
            counts[f"publication:{'published' if entry.published else 'held'}"] += 1
            for reason in entry.reasons:
                counts[f"reason:{reason}"] += 1
        for change in changeset.changes:
            counts[f"change:{change.kind}"] += 1
            counts["changes_unresolved"] += not change.resolved
        for s in sources:
            counts[f"source:{s.change}"] += 1
        counts["draft_validation_failed_checks"] = sum(c.status == "fail" for c in build.validation.checks)
        outputs = [CANDIDATE_FILE, MAPPINGS_FILE, REVIEW_FILE, CHANGESET_FILE, MANIFEST_FILE]
        manifest = UpdateManifest(
            created_at=datetime.now(UTC).isoformat(timespec="seconds"), command=command,
            base_release=base_release.ontology.release_id if base_release else None, base_path=str(base) if base else None,
            base_revision=base_release.ontology.revision if base_release else None, revision=build.draft.revision, sources=sources,
            decisions=f"{decision_file.decisions_id}@{decision_file.decisions_version}" if decision_file else None, seed=declared,
            build=BUILD_DIR, outputs=[*([SEED_FILE] if base_release else []), *([DECISIONS_FILE] if decision_file else []), *outputs],
            counts=dict(sorted(counts.items())),
        )
        for name, model in ((CANDIDATE_FILE, candidate.ontology), (MAPPINGS_FILE, candidate.mappings), (REVIEW_FILE, candidate.review),
                            (CHANGESET_FILE, changeset), (MANIFEST_FILE, manifest)):
            write_json(out / name, model)
    except BaseException:
        shutil.rmtree(out)
        raise
    return UpdateResult(build, candidate, changeset, manifest)
