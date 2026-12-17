"""Stage 4: extraction runs -> profile -> align -> generalize -> a validated cold-start draft ontology.

    OUT/profile/      Stage 1 output (profiles.json, build-manifest.json)
    OUT/align/        Stage 2 output (vocabulary, alignment with proposals, decisions, review)
    OUT/generalize/   Stage 3 output (patterns.json)
    OUT/ontology-draft.json, alignments.json, review.json, validation.json, manifest.json

OUT must not exist; a failed build removes the directory it created. Every stage reads one frozen snapshot; only
extraction data, the explicit seed and the stages' own outputs are read, never a neighboring legacy ontology.json.
The draft is not a release: proposed elements are marked, deferred and rejected ones are only in review.json.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
import shutil

from ..schemas.ontology.alignment import (
    AlignManifest, AlignmentFile, DecisionsFile, ScopedAlias, SeedInfo, VocabularyFile, VocabularyTerm,
)
from ..schemas.ontology.build import (
    DraftAlignmentsFile, DraftManifest, DraftMapping, DraftReviewFile, DraftTarget, ManifestInput, ReviewEntry, ValidationFile,
)
from ..schemas.ontology.candidates import RelationCandidate
from ..schemas.ontology.common import OccurrenceRef
from ..schemas.ontology.ontology import Concept, OntologyDraft
from ..schemas.ontology.patterns import PatternsFile
from .align import ALIGN_MANIFEST_FILE, ALIGNMENT_FILE, DECISIONS_FILE, VOCABULARY_FILE, run_align
from .generalize import PATTERNS_FILE, run_generalize
from .induction.adjudication import Sender
from .induction.constraints import local_constraints, observed_patterns
from .induction.hierarchy import STRUCTURAL_PREDICATES, STRUCTURAL_PREDICATES_VERSION, HierarchyBuilder
from .induction.retrieval import squash
from .induction.signatures import enumerations, predicates, properties, provenance
from .induction.snapshot import ELEMENT_KIND, Snapshot, TermOutcome, sources, strong
from .persistence import PROFILES_FILE, load_input, read_artifact, read_profiles, read_seed, write_json
from .pipeline import run_profile
from .validation import check_draft

DRAFT_FILE = "ontology-draft.json"
ALIGNMENTS_FILE = "alignments.json"
REVIEW_FILE = "review.json"
VALIDATION_FILE = "validation.json"
MANIFEST_FILE = "manifest.json"
STAGES = {"profile": "profile", "align": "align", "generalize": "generalize"}


@dataclass
class BuildResult:
    draft: OntologyDraft
    alignments: DraftAlignmentsFile
    review: DraftReviewFile
    validation: ValidationFile
    manifest: DraftManifest


def revision_of(vocabulary_version: str) -> str:
    return "draft:" + vocabulary_version.removeprefix("provisional:")


def term_outcome(s: Snapshot, term: VocabularyTerm) -> TermOutcome:
    """Whether a Stage 2 term enters the draft. Evidence decides acceptance; identity doubts make it proposed."""
    if term.kind == "relation" and any(squash(s.candidates[m].key) in STRUCTURAL_PREDICATES for m in term.members if m in s.candidates):
        return TermOutcome("rejected", ("structural_predicate",))
    if term.disposition == "seed":
        return TermOutcome("accepted", ("seed",))
    supports = sources([o for c in s.member_candidates(term.term_id) for o in c.observations])
    if term.disposition == "unsupported" or not supports:
        return TermOutcome("deferred", ("no_promotable_evidence",))
    reasons = []
    if term.disposition == "pending_review":
        reasons.append("identity_unresolved")
    elif term.disposition == "conflict":
        reasons.append("identity_conflict")
    elif term.review == "needs_review":
        reasons.append("model_proposed")
    if not strong(supports):
        reasons.append("weak_evidence")
    return TermOutcome("proposed", tuple(reasons)) if reasons else TermOutcome("accepted", ("source_supported",))


def definitions(s: Snapshot) -> dict[str, tuple[str, OccurrenceRef]]:
    """The first (by input, claim) unconditional definition about a concept (a definition claim, or any claim of a
    definition information item), with its information text."""
    found: dict[str, tuple[str, OccurrenceRef]] = {}
    rows = []
    for c in s.profiles.candidates:
        if not isinstance(c, RelationCandidate):
            continue
        for o in c.observations:
            concept = s.own_term(o.subject)
            if concept and o.promotable and not o.context.condition_ids:
                rows.append((o.at.input_id, o.at.record_id, concept, o.claim_type))
    for input_id, record_id, concept, claim_type in sorted(rows):
        info = s.indexes[input_id].claims[record_id][1]
        if claim_type == "definition" or info.kind == "definition":
            found.setdefault(concept, (info.text, OccurrenceRef(input_id=input_id, record_id=record_id)))
    return found


def concepts(s: Snapshot) -> list[Concept]:
    defined = definitions(s)
    out = []
    for term_id, outcome in sorted(s.outcomes.items()):
        term = s.terms[term_id]
        if term.kind not in ("type", "role") or not outcome.in_draft:
            continue
        observations = [o for c in s.member_candidates(term_id) for o in c.observations if o.promotable]
        text, at = defined.get(term_id, (None, None))
        out.append(Concept(
            concept_id=term_id, kind="class" if term.kind == "type" else "role", label=term.label, definition=text,
            definition_source=at, aliases=[ScopedAlias(text=a) for a in term.aliases], occurrences=len(observations),
            documents=len({o.at.input_id for o in observations}), status=outcome.status, reasons=list(outcome.reasons),
            provenance=provenance(s, term_id, observations),
        ))
    return out


def mappings(s: Snapshot, draft: OntologyDraft) -> list[DraftMapping]:
    status = {
        **{c.concept_id: c.status for c in draft.concepts}, **{p.property_id: p.status for p in draft.properties},
        **{p.predicate_id: p.status for p in draft.predicates},
    }
    pattern_at = {(o.at.input_id, o.at.record_id): p.pattern_id for p in s.patterns.patterns for o in p.occurrences}
    # A structural claim (is-a, part-of, ...) maps to the hierarchy edge it supports, not to a predicate.
    edge_at = {
        (x.at.input_id, x.at.record_id): e.edge_id for e in draft.hierarchy if "explicit_claim" in e.provenance.basis
        for x in e.provenance.sources if x.at.record_id.startswith("CL_")
    }
    out = []
    for m in s.alignment.mappings:
        term_id = m.target.term_id
        edge = edge_at.get((m.at.input_id, m.at.record_id)) if s.outcomes[term_id].reasons == ("structural_predicate",) else None
        if edge:
            status[edge] = next(e.status for e in draft.hierarchy if e.edge_id == edge)
        in_draft = term_id in status or edge is not None
        if not m.promotable:
            review = "excluded"
        elif not in_draft:
            review = "deferred"
        else:
            review = "needs_review" if m.review == "needs_review" or status[edge or term_id] == "proposed" else "auto"
        pattern = pattern_at.get((m.at.input_id, m.at.record_id)) if m.kind in ("event_use", "relationship_use") else None
        out.append(DraftMapping(
            at=m.at, candidate_id=m.candidate_id, kind=m.kind, stage2_term=m.target,
            target=DraftTarget(
                element_id=edge or term_id, element_kind="hierarchy_edge" if edge else ELEMENT_KIND[s.kind(term_id)],  # type: ignore[arg-type]
                revision=draft.revision,
            ) if in_draft and review != "deferred" else None,
            review=review, promotable=m.promotable, exclusion=m.exclusion, pattern_id=pattern,  # type: ignore[arg-type]
        ))
    return out


def review_entries(s: Snapshot, draft: OntologyDraft, hierarchy_review: list[ReviewEntry]) -> list[ReviewEntry]:
    entries = list(hierarchy_review)
    elements = {
        **{c.concept_id: c for c in draft.concepts}, **{p.property_id: p for p in draft.properties},
        **{p.predicate_id: p for p in draft.predicates},
    }
    for term_id, outcome in sorted(s.outcomes.items()):
        term = s.terms[term_id]
        kind = ELEMENT_KIND[term.kind]
        element = elements.get(term_id)
        result, reasons = (element.status, element.reasons) if element else (outcome.outcome, list(outcome.reasons))
        entries.append(ReviewEntry(
            item_id=f"{kind}:{term_id}", element_kind=kind, element_id=term_id, outcome=result,  # type: ignore[arg-type]
            reasons=reasons, message=f"{term.kind} {term.label!r} ({term.disposition}): " + ", ".join(reasons),
            sources=[x.at for x in element.provenance.sources] if element else [],
            derived_from=sorted({*term.members, *term.decision_ids}),
        ))
    for e in draft.enumerations:
        entries.append(ReviewEntry(
            item_id=f"enumeration:{e.enumeration_id}", element_kind="enumeration", element_id=e.enumeration_id, outcome=e.status,
            reasons=e.reasons, message=f"{len(e.observed_values)} observed value(s) of {e.property_id}; the set is not closed",
            sources=[x.at for x in e.provenance.sources], derived_from=e.provenance.derived_from,
        ))
    for c in draft.constraints:
        entries.append(ReviewEntry(
            item_id=f"constraint:{c.constraint_id}", element_kind="constraint", element_id=c.constraint_id, outcome=c.status,
            reasons=c.reasons, message=f"{c.level} {c.kind} on {c.about}: {c.support.support}/{c.support.eligible} "
            f"({c.support.missing} unknown, {len(c.support.counterexamples)} counterexamples)",
            sources=[x.at for x in c.provenance.sources], derived_from=c.provenance.derived_from,
        ))
    return sorted(entries, key=lambda r: r.item_id)


def compile_draft(s: Snapshot) -> tuple[OntologyDraft, DraftAlignmentsFile, DraftReviewFile]:
    """Deterministic compilation of one frozen snapshot. Term outcomes come first; every later pass only reads them."""
    s.outcomes = {t.term_id: term_outcome(s, t) for t in s.vocabulary.terms}
    hierarchy = HierarchyBuilder(s).build()
    preds = predicates(s, hierarchy.edges)
    props = properties(s)
    in_draft = {p.property_id for p in props}
    revision = revision_of(s.vocabulary.vocabulary_version)
    draft = OntologyDraft(
        revision=revision, vocabulary_version=s.vocabulary.vocabulary_version, seed=s.vocabulary.seed,
        inputs=sorted(i.input_id for i in s.profiles.inputs), concepts=concepts(s), properties=props, predicates=preds,
        hierarchy=hierarchy.edges, enumerations=enumerations(s, in_draft),
        constraints=sorted([*observed_patterns(s, preds), *local_constraints(s, in_draft)], key=lambda c: c.constraint_id),
    )
    alignments = DraftAlignmentsFile(revision=revision, vocabulary_version=draft.vocabulary_version, mappings=mappings(s, draft))
    review = DraftReviewFile(revision=revision, entries=review_entries(s, draft, hierarchy.review))
    return draft, alignments, review


def counts(draft: OntologyDraft, alignments: DraftAlignmentsFile, review: DraftReviewFile, validation: ValidationFile) -> dict[str, int]:
    c: Counter[str] = Counter()
    for name in ("concepts", "properties", "predicates", "hierarchy", "enumerations", "constraints"):
        c[f"draft:{name}"] = len(getattr(draft, name))
    for e in draft.hierarchy:
        c[f"draft:hierarchy:{e.relation}"] += 1
    for k in draft.constraints:
        c[f"draft:constraints:{k.level}"] += 1
    for r in review.entries:
        c[f"outcome:{r.outcome}"] += 1
        c[f"outcome:{r.element_kind}:{r.outcome}"] += 1
        if r.outcome != "accepted":
            for reason in r.reasons:
                c[f"reason:{r.outcome}:{reason}"] += 1
    for m in alignments.mappings:
        c[f"mappings:{m.review}"] += 1
    c["validation_failed_checks"] = sum(k.status == "fail" for k in validation.checks)
    c["validation_warnings"] = sum(k.status == "warn" for k in validation.checks)
    return dict(sorted(c.items()))


def _read(path: Path, model: type) -> object:
    artifact = read_artifact(path)
    if not isinstance(artifact, model):
        raise ValueError(f"{path}: expected {model.__name__}, found {type(artifact).__name__}")
    return artifact


def run_build(
    inputs: list[str], out: Path, command: list[str], *, seed: Path | None = None, send: Sender | None = None,
    replay: Path | None = None, workers: int = 1, max_calls: int = 100, top_k: int = 5, min_score: float = 0.2,
    generalize: bool = True,
) -> BuildResult:
    """Build a draft into a new directory OUT. Raises FileExistsError before reading anything when OUT exists."""
    if out.exists():
        raise FileExistsError(f"{out} already exists; choose a new output directory")
    seed_file = read_seed(seed) if seed else None  # fail on a bad seed before anything is written
    out.mkdir(parents=True)
    try:
        run_profile(inputs, out / STAGES["profile"], command)
        profiles_path = out / STAGES["profile"] / PROFILES_FILE
        run_align(
            profiles_path, out / STAGES["align"], command, seed=seed, send=send, replay=replay, top_k=top_k,
            min_score=min_score, max_calls=max_calls, workers=workers,
        )
        run_generalize(inputs, profiles_path, out / STAGES["align"], out / STAGES["generalize"], command, enabled=generalize, workers=workers)
        align_dir = out / STAGES["align"]
        snapshot = Snapshot(
            profiles=read_profiles(profiles_path), vocabulary=_read(align_dir / VOCABULARY_FILE, VocabularyFile),  # type: ignore[arg-type]
            alignment=_read(align_dir / ALIGNMENT_FILE, AlignmentFile), decisions=_read(align_dir / DECISIONS_FILE, DecisionsFile),  # type: ignore[arg-type]
            patterns=_read(out / STAGES["generalize"] / PATTERNS_FILE, PatternsFile), seed=seed_file,  # type: ignore[arg-type]
            loaded=sorted((load_input(spec) for spec in inputs), key=lambda i: i.input_id),
        )
        draft, alignments, review = compile_draft(snapshot)
        validation = check_draft(draft, alignments, review, snapshot.profiles, snapshot.patterns)
        align_manifest = _read(align_dir / ALIGN_MANIFEST_FILE, AlignManifest)
        manifest = DraftManifest(
            created_at=datetime.now(UTC).isoformat(timespec="seconds"), command=command,
            adjudication=align_manifest.adjudication, generalization=snapshot.patterns.mode,  # type: ignore[attr-defined]
            inputs=[
                ManifestInput(input_id=i.input_id, path=i.path, schema_version=i.manifest.schema_version, files_read=sorted(i.files_read))
                for i in snapshot.loaded
            ],
            seed=SeedInfo(seed_id=seed_file.seed_id, seed_version=seed_file.seed_version, terms=len(seed_file.terms)) if seed_file else None,
            revision=draft.revision, intermediate=dict(STAGES), structural_predicates=STRUCTURAL_PREDICATES_VERSION,
            outputs=[DRAFT_FILE, ALIGNMENTS_FILE, REVIEW_FILE, VALIDATION_FILE, MANIFEST_FILE],
            counts=counts(draft, alignments, review, validation),
        )
        for name, model in ((DRAFT_FILE, draft), (ALIGNMENTS_FILE, alignments), (REVIEW_FILE, review), (VALIDATION_FILE, validation), (MANIFEST_FILE, manifest)):
            write_json(out / name, model)
    except BaseException:
        shutil.rmtree(out)
        raise
    return BuildResult(draft, alignments, review, validation, manifest)


def outcome_summary(review: DraftReviewFile) -> dict[str, tuple[int, dict[str, int]]]:
    """Outcome -> (entries, reason -> count), for the CLI report. An entry can carry several reasons."""
    entries: Counter[str] = Counter(r.outcome for r in review.entries)
    table: dict[str, Counter[str]] = defaultdict(Counter)
    for r in review.entries:
        table[r.outcome].update(r.reasons)
    return {k: (entries[k], dict(sorted(table[k].items()))) for k in sorted(entries)}
