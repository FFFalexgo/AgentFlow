"""One frozen snapshot of everything a draft build reads: Stage 1-3 artifacts, the optional seed and the extraction runs.

Nothing here changes after construction; the hierarchy, signature and constraint passes only read it and return proposals.
"""

from collections import defaultdict
from dataclasses import dataclass, field

from ...schemas.ontology.alignment import DecisionsFile, SeedFile, VocabularyFile, VocabularyTerm, AlignmentFile
from ...schemas.ontology.build import ProfilesFile
from ...schemas.ontology.candidates import Candidate, TermRef
from ...schemas.ontology.common import OccurrenceRef
from ...schemas.ontology.ontology import ElementStatus, ReasonCode, SourceSupport
from ...schemas.ontology.patterns import PatternsFile
from .index import GraphIndex, build_index
from .profiling import LoadedInput, norm

# Stage 2 term kind -> draft element kind.
ELEMENT_KIND = {"type": "concept", "role": "concept", "property": "property", "relation": "predicate", "event_type": "predicate"}
STRONG_EVIDENCE = ("exact", "line_only")


@dataclass(frozen=True)
class TermOutcome:
    """Whether a vocabulary term enters the draft: accepted, proposed, or (deferred) only reviewed."""

    outcome: str
    reasons: tuple[ReasonCode, ...]

    @property
    def in_draft(self) -> bool:
        return self.outcome in ("accepted", "proposed")

    @property
    def status(self) -> ElementStatus:
        return "accepted" if self.outcome == "accepted" else "proposed"


@dataclass
class Snapshot:
    profiles: ProfilesFile
    vocabulary: VocabularyFile
    alignment: AlignmentFile
    decisions: DecisionsFile
    patterns: PatternsFile
    seed: SeedFile | None
    loaded: list[LoadedInput]
    candidates: dict[str, Candidate] = field(init=False)
    terms: dict[str, VocabularyTerm] = field(init=False)
    term_of: dict[str, str] = field(init=False)
    indexes: dict[str, GraphIndex] = field(init=False)
    outcomes: dict[str, TermOutcome] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.candidates = {c.candidate_id: c for c in self.profiles.candidates}
        self.terms = {t.term_id: t for t in self.vocabulary.terms}
        self.term_of = {}
        for term in self.vocabulary.terms:
            for member in term.members:
                self.term_of[member] = term.term_id
        self.indexes = {i.input_id: build_index(i.result) for i in self.loaded}

    def in_draft(self, term_id: str | None) -> bool:
        return term_id is not None and term_id in self.outcomes and self.outcomes[term_id].in_draft

    def kind(self, term_id: str) -> str:
        return self.terms[term_id].kind

    def own_term(self, ref: TermRef) -> str | None:
        """The concept a type reference or role entity names itself (not the type it falls under)."""
        if ref.form != "entity" or ref.label is None:
            return None
        prefix = {"type_reference": "type", "role": "role"}.get(ref.entity_kind or "")
        return self.term_of.get(f"{prefix}:{norm(ref.label)}") if prefix else None

    def type_term(self, ref: TermRef) -> str | None:
        """The concept an entity or attribute owner is, or is an instance of; None when untyped or ambiguous."""
        if ref.form == "literal":
            return None
        if ref.entity_kind == "role":
            return self.own_term(ref)
        return self.term_of.get(f"type:{ref.type_keys[0]}") if len(ref.type_keys) == 1 else None

    def member_candidates(self, term_id: str) -> list[Candidate]:
        return [self.candidates[m] for m in self.terms[term_id].members if m in self.candidates]


def sources(observations: list) -> list[SourceSupport]:
    """Promotable observations as source support, one per occurrence, with all their evidence."""
    grouped: dict[tuple[str, str, str], list] = defaultdict(list)
    refs: dict[tuple[str, str, str], OccurrenceRef] = {}
    for o in observations:
        if not o.promotable:
            continue
        key = (o.at.input_id, o.at.record_id, o.at.path or "")
        refs[key] = o.at
        for e in o.evidence:
            if e not in grouped[key]:
                grouped[key].append(e)
    return [SourceSupport(at=refs[k], evidence=sorted(grouped[k], key=lambda e: (e.line, e.status))) for k in sorted(grouped)]


def strong(supports: list[SourceSupport]) -> bool:
    return any(e.status in STRONG_EVIDENCE for s in supports for e in s.evidence)
