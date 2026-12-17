"""Persisted artifacts of the align stage: seed vocabulary, retrieved pairs and decisions, provisional vocabulary,
occurrence mappings, hierarchy proposals, review items and the stage manifest.

Candidate-to-candidate decisions (`DecisionsFile`) and occurrence-to-term mappings (`AlignmentFile`) are separate
artifacts, so a shared concept never erases the local context of an occurrence.
"""

from typing import Literal, Self

from pydantic import Field, model_validator

from ..common.base import Contract, Text

from .common import (
    ALIGN_MANIFEST_FORMAT, ALIGNMENT_FORMAT, DECISIONS_FORMAT, REVIEW_FORMAT, SEED_FORMAT, VOCABULARY_FORMAT,
    EvidenceStatus, OccurrenceRef,
)

# Value candidates stay occurrence-level in this stage; the vocabulary holds these kinds.
TermKind = Literal["type", "role", "property", "relation", "event_type"]
Relation = Literal["equivalent", "narrower", "broader", "related", "role_of", "distinct", "unresolved"]
Channel = Literal["explicit", "lexical", "semantic", "role", "attribute"]
Basis = Literal[
    "explicit_id", "explicit_alias", "seed_alias", "seed_label", "explicit_qualifier",
    "model", "no_model", "model_budget", "model_rejected", "model_error",
]
ReviewStatus = Literal["accepted", "proposed", "pending"]
MappingKind = Literal["membership", "type_reference", "property_reference", "relationship_use", "role_use", "event_use"]
Disposition = Literal["seed", "merged", "new_concept", "pending_review", "conflict", "unsupported"]


class ItemRef(Contract):
    """A profile candidate (by candidate_id) or a seed term (by term_id)."""

    source: Literal["candidate", "seed"]
    id: Text


class ScopedAlias(Contract):
    text: Text
    owner_type: Text | None = Field(default=None, description="Property aliases only: the alias holds for this owner type key.")


class SeedTerm(Contract):
    term_id: Text
    kind: TermKind
    label: Text
    aliases: list[ScopedAlias] = Field(default_factory=list)
    definition: Text | None = None
    owner_type: Text | None = Field(default=None, description="Property terms: the owner type key.")
    type_hints: list[Text] = Field(default_factory=list)
    predicates: list[Text] = Field(default_factory=list)
    roles: list[Text] = Field(default_factory=list)
    attributes: list[Text] = Field(default_factory=list)
    explicit_ids: list[Text] = Field(
        default_factory=list, description="Candidate IDs the seed declares to be this term, even when lexically distant.",
    )
    broader: list[Text] = Field(
        default_factory=list,
        description="Reviewed direct parents (seed term IDs of the same kind): subclass_of for types, subproperty_of otherwise.",
    )


class SeedFile(Contract):
    """A frozen, versioned, reviewed vocabulary. Terms here keep their IDs and are never merged with each other."""

    artifact: Literal["ontology-seed"] = "ontology-seed"
    format_version: Literal["ontology-seed/1.0"] = SEED_FORMAT
    seed_id: Text
    seed_version: Text
    terms: list[SeedTerm]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        ids = [t.term_id for t in self.terms]
        if len(ids) != len(set(ids)):
            raise ValueError("seed term IDs must be unique")
        kinds = {t.term_id: t.kind for t in self.terms}
        for term in self.terms:
            for parent in term.broader:
                if kinds.get(parent) != term.kind:
                    raise ValueError(f"seed term {term.term_id}: broader {parent!r} is not a seed term of kind {term.kind}")
        return self


class SeedInfo(Contract):
    seed_id: Text
    seed_version: Text
    terms: int = Field(ge=0)


class ChannelScore(Contract):
    channel: Channel
    score: float = Field(ge=0, le=1)


class RetrievedPair(Contract):
    """A deduplicated pair with the score of every channel that retrieved it, kept separately observable."""

    pair_id: Text
    a: ItemRef
    b: ItemRef
    kind_a: TermKind
    kind_b: TermKind
    channels: list[ChannelScore] = Field(min_length=1)
    scores: list[ChannelScore] = Field(description="Every channel's score for the pair, retrieved or not.")
    only_a: list[Text] = Field(default_factory=list, description="Label tokens only side a carries (possible qualifiers).")
    only_b: list[Text] = Field(default_factory=list)


class Cite(Contract):
    """One supporting evidence item, resolved to its source occurrence."""

    id: Text
    at: OccurrenceRef
    line: int = Field(ge=1)
    status: EvidenceStatus


class Decision(Contract):
    """`subject relation object`: narrower means subject is narrower than object; role_of means subject is the role of object."""

    decision_id: Text
    pair_id: Text
    subject: ItemRef
    object: ItemRef
    relation: Relation
    basis: Basis
    review_status: ReviewStatus
    evidence: list[Cite] = Field(default_factory=list)
    rationale: Text | None = None
    rejected_reason: Text | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.relation == "unresolved") != (self.review_status == "pending"):
            raise ValueError("a decision is pending exactly when it is unresolved")
        if self.relation != "unresolved" and not self.evidence:
            raise ValueError("a resolved decision needs supporting evidence")
        return self


class RetrievalSettings(Contract):
    top_k: int = Field(ge=1)
    min_score: float = Field(ge=0, le=1)
    exhaustive: bool


class DecisionsFile(Contract):
    artifact: Literal["ontology-candidate-decisions"] = "ontology-candidate-decisions"
    format_version: Literal["ontology-candidate-decisions/1.0"] = DECISIONS_FORMAT
    seed: SeedInfo | None = None
    retrieval: RetrievalSettings
    pairs: list[RetrievedPair]
    decisions: list[Decision]


class VocabularyTerm(Contract):
    term_id: Text
    kind: TermKind
    label: Text
    origin: Literal["seed", "induced"]
    disposition: Disposition
    review: Literal["auto", "needs_review"] = Field(
        description="needs_review: a model proposal, an unresolved match or a conflict stands behind the term.",
    )
    aliases: list[Text] = Field(default_factory=list)
    members: list[Text] = Field(default_factory=list, description="Candidate IDs mapped to the term.")
    decision_ids: list[Text] = Field(default_factory=list, description="Equivalence decisions that formed the term.")
    occurrences: int = Field(ge=0)
    promotable_occurrences: int = Field(ge=0)


class Conflict(Contract):
    conflict_id: Text
    code: Literal["equivalence_contradiction", "seed_identity_collision"]
    members: list[ItemRef] = Field(min_length=2)
    decision_ids: list[Text]
    message: Text


class VocabularyFile(Contract):
    """Provisional canonical vocabulary: reproducible, reviewable, not an ontology release."""

    artifact: Literal["ontology-vocabulary"] = "ontology-vocabulary"
    format_version: Literal["ontology-vocabulary/1.0"] = VOCABULARY_FORMAT
    vocabulary_version: Text
    seed: SeedInfo | None = None
    terms: list[VocabularyTerm]
    conflicts: list[Conflict]


class TermTarget(Contract):
    term_id: Text
    vocabulary_version: Text


class Mapping(Contract):
    at: OccurrenceRef
    candidate_id: Text
    kind: MappingKind
    target: TermTarget
    review: Literal["auto", "needs_review", "excluded"]
    promotable: bool
    exclusion: Literal["unresolved_claim"] | None = None


class Proposal(Contract):
    """A directed proposal for later validation; never part of the vocabulary."""

    proposal_id: Text
    relation: Literal["narrower_than", "role_of", "related_to"]
    subject: Text = Field(description="A term ID; for role_of, the role.")
    object: Text
    decision_ids: list[Text]
    review_status: ReviewStatus


class AlignmentFile(Contract):
    artifact: Literal["ontology-alignment"] = "ontology-alignment"
    format_version: Literal["ontology-alignment/1.0"] = ALIGNMENT_FORMAT
    vocabulary_version: Text
    mappings: list[Mapping]
    proposals: list[Proposal]


class ReviewItem(Contract):
    item_id: Text
    code: Literal["pending_pair", "conflict", "ambiguous_candidate", "unsupported_candidate", "model_rejected", "needs_review_term"]
    refs: list[ItemRef] = Field(default_factory=list)
    decision_ids: list[Text] = Field(default_factory=list)
    message: Text


class ReviewFile(Contract):
    artifact: Literal["ontology-review"] = "ontology-review"
    format_version: Literal["ontology-review/1.0"] = REVIEW_FORMAT
    items: list[ReviewItem]


class AlignManifest(Contract):
    artifact: Literal["ontology-align-manifest"] = "ontology-align-manifest"
    format_version: Literal["ontology-align-manifest/1.0"] = ALIGN_MANIFEST_FORMAT
    stage: Literal["align"] = "align"
    created_at: Text
    command: list[str]
    profiles: Text
    seed: SeedInfo | None = None
    adjudication: Literal["none", "replay", "model"]
    outputs: list[Text]
    counts: dict[str, int]
