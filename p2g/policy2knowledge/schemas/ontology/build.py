"""Persisted envelopes: the profile stage (profiles, findings, build manifest) and the draft build (occurrence
mappings, review, validation report and draft manifest)."""

from typing import Literal, Self

from pydantic import Field, model_validator

from ..common.base import Contract, SchemaVersion, Text

from .alignment import MappingKind, SeedInfo, TermTarget
from .candidates import Candidate
from .common import (
    BUILD_MANIFEST_FORMAT, DRAFT_ALIGNMENTS_FORMAT, DRAFT_MANIFEST_FORMAT, DRAFT_REVIEW_FORMAT, PROFILES_FORMAT,
    VALIDATION_FORMAT, InputId, OccurrenceRef, Severity,
)
from .ontology import Outcome, ReasonCode

# `evidence_*` codes judge how well a mention was located, never whether the statement is certain.
FindingCode = Literal[
    "unresolved_claim", "unresolved_claim_without_issue",
    "evidence_ambiguous_span", "evidence_mention_not_found", "evidence_unverified",
    "inferred_rule_excluded", "rule_without_event", "condition_unrepresented", "condition_unused",
    "information_without_semantics", "orphan_information", "entity_untyped", "entity_unused",
]


class Finding(Contract):
    code: FindingCode
    severity: Severity
    input_id: InputId
    at: OccurrenceRef | None = None
    message: Text


class SourceIdentity(Contract):
    path: Text
    sha256: Text
    line_count: int = Field(ge=1)
    declared_policy_id: Text | None = None
    declared_version: Text | None = None


class RunIdentity(Contract):
    model: Text
    code_version: Text
    started_at: Text


class InputProfile(Contract):
    """One extraction run and what it covers. Counts are over the whole run, so a thin run is visible."""

    input_id: InputId
    schema_version: SchemaVersion
    source: SourceIdentity | None = None
    run: RunIdentity
    files_read: list[Text]
    coverage: dict[str, int]
    nodes: dict[str, int]
    edges: dict[str, int]


class ProfilesFile(Contract):
    artifact: Literal["ontology-profiles"] = "ontology-profiles"
    format_version: Literal["ontology-profiles/1.0"] = PROFILES_FORMAT
    extraction_schema_version: Literal["2.5"] = "2.5"
    inputs: list[InputProfile] = Field(min_length=1)
    candidates: list[Candidate] = Field(min_length=1)
    findings: list[Finding]


class ManifestInput(Contract):
    input_id: InputId
    path: Text
    schema_version: SchemaVersion
    files_read: list[Text]


class BuildManifest(Contract):
    artifact: Literal["ontology-build-manifest"] = "ontology-build-manifest"
    format_version: Literal["ontology-build-manifest/1.0"] = BUILD_MANIFEST_FORMAT
    stage: Literal["profile"]
    created_at: Text
    command: list[str]
    inputs: list[ManifestInput] = Field(min_length=1)
    outputs: list[Text]
    candidate_counts: dict[str, int]
    finding_counts: dict[str, int]


ElementKind = Literal["concept", "property", "predicate", "hierarchy_edge"]


class DraftTarget(Contract):
    element_id: Text
    element_kind: ElementKind
    revision: Text


class DraftMapping(Contract):
    """One occurrence mapped to a draft element. The Stage 2 term it came through is kept with its vocabulary version."""

    at: OccurrenceRef
    candidate_id: Text
    kind: MappingKind
    stage2_term: TermTarget
    target: DraftTarget | None = Field(default=None, description="Null when the term did not enter the draft.")
    review: Literal["auto", "needs_review", "excluded", "deferred"]
    promotable: bool
    exclusion: Literal["unresolved_claim"] | None = None
    pattern_id: Text | None = Field(default=None, description="The Stage 3 pattern whose occurrence this record is.")

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.review == "deferred" and self.target is not None or self.review in ("auto", "needs_review") and self.target is None:
            raise ValueError("a deferred mapping has no draft target; an auto or needs_review mapping has one")
        if self.promotable == (self.review == "excluded"):
            raise ValueError("a mapping is excluded exactly when its occurrence is not promotable")
        return self


class DraftAlignmentsFile(Contract):
    artifact: Literal["ontology-draft-alignments"] = "ontology-draft-alignments"
    format_version: Literal["ontology-draft-alignments/1.0"] = DRAFT_ALIGNMENTS_FORMAT
    revision: Text
    vocabulary_version: Text
    mappings: list[DraftMapping]


class ReviewEntry(Contract):
    """The outcome of one candidate element, with its reasons. Deferred and rejected elements live only here."""

    item_id: Text
    element_kind: Literal["concept", "property", "predicate", "hierarchy_edge", "enumeration", "constraint", "hypothesis"]
    element_id: Text
    outcome: Outcome
    reasons: list[ReasonCode] = Field(min_length=1)
    message: Text
    sources: list[OccurrenceRef] = Field(default_factory=list)
    derived_from: list[Text] = Field(default_factory=list)


class DraftReviewFile(Contract):
    artifact: Literal["ontology-draft-review"] = "ontology-draft-review"
    format_version: Literal["ontology-draft-review/1.0"] = DRAFT_REVIEW_FORMAT
    revision: Text
    entries: list[ReviewEntry]


class Check(Contract):
    name: Text
    status: Literal["pass", "warn", "fail"]
    checked: int = Field(ge=0)
    problems: list[Text] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.status == "pass") != (not self.problems):
            raise ValueError("a check passes exactly when it lists no problems")
        return self


class ValidationFile(Contract):
    artifact: Literal["ontology-validation"] = "ontology-validation"
    format_version: Literal["ontology-validation/1.0"] = VALIDATION_FORMAT
    revision: Text
    status: Literal["valid", "invalid"]
    checks: list[Check]
    coverage: dict[str, int]

    @model_validator(mode="after")
    def _status(self) -> Self:
        if (self.status == "invalid") != any(c.status == "fail" for c in self.checks):
            raise ValueError("a report is invalid exactly when a check fails")
        return self


class DraftManifest(Contract):
    artifact: Literal["ontology-draft-manifest"] = "ontology-draft-manifest"
    format_version: Literal["ontology-draft-manifest/1.0"] = DRAFT_MANIFEST_FORMAT
    stage: Literal["build"] = "build"
    created_at: Text
    command: list[str]
    adjudication: Literal["none", "replay", "model"]
    generalization: Literal["anti_unification", "none"]
    inputs: list[ManifestInput] = Field(min_length=1)
    seed: SeedInfo | None = None
    revision: Text
    intermediate: dict[str, Text] = Field(description="Stage name -> directory, relative to the build directory.")
    structural_predicates: Text = Field(description="Version of the structural-predicate lexicon read for explicit hierarchy claims.")
    outputs: list[Text]
    counts: dict[str, int]
