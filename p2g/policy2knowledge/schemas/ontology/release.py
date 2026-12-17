"""Stage 5 contracts: review decisions, the source inventory, the released ontology with its mappings and review,
the typed changeset, and the update and release manifests.

A release reuses the draft's element models: it is the published subset of one candidate, never a second ontology
model. A candidate (`status: candidate`) is what `update` writes; `publish` copies it into a new version directory
with `status: released` and its `release_id`. Generating, validating and publishing stay separate steps.
"""

from typing import Literal, Self

from pydantic import Field, model_validator

from ..common.base import Contract, Text

from .alignment import SeedInfo
from .build import DraftMapping
from .common import (
    CHANGESET_FORMAT, RELEASE_FORMAT, RELEASE_MANIFEST_FORMAT, RELEASE_MAPPINGS_FORMAT, RELEASE_REVIEW_FORMAT,
    REVIEW_DECISIONS_FORMAT, UPDATE_MANIFEST_FORMAT, InputId, OccurrenceRef,
)
from .ontology import Concept, Constraint, EnumerationCandidate, HierarchyEdge, Outcome, PredicateDef, PropertyDef

# approve/reject: publish or hold back a candidate element. merge/split/retire/redefine change a released element and
# are the only way such a change is published. promote makes a constraint an axiom. accept_drift approves a probe's
# changed answer.
DecisionAction = Literal["approve", "reject", "merge", "split", "retire", "redefine", "promote", "accept_drift"]
ReleaseElementKind = Literal["concept", "property", "predicate", "hierarchy_edge", "enumeration", "constraint"]


class SplitTarget(Contract):
    element_id: Text = Field(description="The new element; it must not exist in the base release.")
    label: Text
    members: list[Text] = Field(min_length=1, description="Candidate IDs that move from the split element to the new one.")


class ReviewDecision(Contract):
    decision_id: Text
    action: DecisionAction
    element_id: Text | None = Field(default=None, description="The element decided on; every action but accept_drift.")
    into: Text | None = Field(default=None, description="merge only: the surviving element.")
    split: SplitTarget | None = None
    probe_id: Text | None = Field(default=None, description="accept_drift only: the probe whose changed answer is approved.")
    rationale: Text
    reviewer: Text | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.action == "accept_drift") != (self.probe_id is not None) or (self.action == "accept_drift") == (self.element_id is not None):
            raise ValueError("accept_drift names a probe and no element; every other action names an element and no probe")
        if (self.action == "merge") != (self.into is not None):
            raise ValueError("into is given on, and only on, a merge")
        if (self.action == "split") != (self.split is not None):
            raise ValueError("split is given on, and only on, a split")
        if self.into is not None and self.into == self.element_id:
            raise ValueError("an element cannot be merged into itself")
        return self


class ReviewDecisionsFile(Contract):
    """Explicit, versioned reviewer decisions. Nothing destructive happens to a released element without one."""

    artifact: Literal["ontology-review-decisions"] = "ontology-review-decisions"
    format_version: Literal["ontology-review-decisions/1.0"] = REVIEW_DECISIONS_FORMAT
    decisions_id: Text
    decisions_version: Text
    decisions: list[ReviewDecision]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        if len({d.decision_id for d in self.decisions}) != len(self.decisions):
            raise ValueError("decision IDs must be unique")
        return self


class RunRef(Contract):
    """The run identity the extraction manifest states; compared field by field, no new hash is computed."""

    source_sha256: Text | None = None
    source_path: Text | None = None
    declared_policy_id: Text | None = None
    declared_version: Text | None = None
    started_at: Text
    model: Text
    code_version: Text


class InventoryEntry(Contract):
    """One source of a candidate or release. Only `--retire` makes a source inactive; omitting it changes nothing."""

    input_id: InputId
    path: Text
    run: RunRef
    status: Literal["active", "retired"]
    change: Literal["added", "changed", "unchanged", "retired"] = Field(description="Relative to the base release; cold start: added.")
    named: bool = Field(description="Given as an input of this update; false: carried forward from the base inventory.")


class Identity(Contract):
    element_id: Text
    members: list[Text] = Field(description="Stage 1 candidate IDs that map to the element; the base of stable IDs.")


class MigrationRecord(Contract):
    """A merge (redirect), split or retirement. Records are cumulative across releases and never edited."""

    kind: Literal["merge", "split", "retire"]
    element_id: Text
    into: Text | None = Field(default=None, description="merge: the surviving element; split: the new element.")
    members: list[Text] = Field(default_factory=list, description="split: the candidate IDs that moved.")
    decision_id: Text
    release: Text | None = Field(default=None, description="The release that published the record; null in a candidate.")

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.kind == "retire") != (self.into is None) or (self.kind == "split") != bool(self.members):
            raise ValueError("a merge or split names where the element went (a split also its members); a retirement does not")
        return self


class OntologyRelease(Contract):
    """The published subset of one candidate: only elements that are accepted or approved, supported by current
    sources or a declared seed, not retired, and whose references are published too."""

    artifact: Literal["ontology-release"] = "ontology-release"
    format_version: Literal["ontology-release/1.0"] = RELEASE_FORMAT
    status: Literal["candidate", "released"]
    release_id: Text | None = Field(default=None, description="Set by publish; null in a candidate.")
    base_release: Text | None = None
    revision: Text = Field(description="The draft revision the candidate was compiled from; every mapping targets it.")
    vocabulary_version: Text
    extraction_schema_version: Literal["2.5"] = "2.5"
    seed: SeedInfo | None = Field(default=None, description="A declared, reviewed seed (never the release-derived one).")
    sources: list[InventoryEntry] = Field(min_length=1)
    concepts: list[Concept]
    properties: list[PropertyDef]
    predicates: list[PredicateDef]
    hierarchy: list[HierarchyEdge]
    enumerations: list[EnumerationCandidate]
    constraints: list[Constraint]
    identities: list[Identity]
    migrations: list[MigrationRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.status == "released") != (self.release_id is not None):
            raise ValueError("a released ontology, and only one, has a release_id")
        elements = [*self.concepts, *self.properties, *self.predicates, *self.hierarchy, *self.enumerations, *self.constraints]
        if any(e.status == "proposed" and "review_approved" not in e.reasons for e in elements):
            raise ValueError("a proposed element is published only with a review approval")
        if any(c.level == "observed_pattern" for c in self.constraints):
            raise ValueError("an observed pattern is never published")
        return self


class ReleaseMappingsFile(Contract):
    artifact: Literal["ontology-release-mappings"] = "ontology-release-mappings"
    format_version: Literal["ontology-release-mappings/1.0"] = RELEASE_MAPPINGS_FORMAT
    release_id: Text | None = None
    revision: Text
    vocabulary_version: Text
    mappings: list[DraftMapping] = Field(description="Targets are published elements only; anything else is deferred or excluded.")


PublicationReason = Literal[
    "accepted", "review_approved", "not_reviewed", "observed_only", "review_rejected", "retired", "merged",
    "no_support", "dependency_not_published", "draft_deferred", "draft_rejected",
]


class PublicationEntry(Contract):
    element_id: Text
    element_kind: Literal["concept", "property", "predicate", "hierarchy_edge", "enumeration", "constraint", "hypothesis"]
    draft_outcome: Outcome
    published: bool
    reasons: list[PublicationReason] = Field(min_length=1)
    decision_ids: list[Text] = Field(default_factory=list)
    message: Text


class ReleaseReviewFile(Contract):
    """Every candidate element's publication outcome, and the decisions applied. Held-back elements stay visible here."""

    artifact: Literal["ontology-release-review"] = "ontology-release-review"
    format_version: Literal["ontology-release-review/1.0"] = RELEASE_REVIEW_FORMAT
    revision: Text
    decisions: list[ReviewDecision] = Field(default_factory=list)
    entries: list[PublicationEntry]


ChangeKind = Literal[
    "element_added", "element_removed", "element_modified", "definition_changed", "members_added", "members_removed",
    "aliases_changed", "support_changed", "support_lost", "local_constraint_changed", "merged", "split", "retired", "promoted",
]


class Change(Contract):
    change_id: Text
    kind: ChangeKind
    element_id: Text
    element_kind: ReleaseElementKind
    impact: Literal["low", "high"] = Field(description="high: changes what a released element means; it needs a decision.")
    fields: list[Text] = Field(default_factory=list)
    before: Text | None = None
    after: Text | None = None
    revoked: list[OccurrenceRef] = Field(default_factory=list, description="Base evidence no longer valid (changed, retired or gone).")
    added: list[OccurrenceRef] = Field(default_factory=list)
    affected_mappings: list[OccurrenceRef] = Field(default_factory=list, description="Occurrences whose target changed.")
    decision_ids: list[Text] = Field(default_factory=list)
    requires_decision: bool
    resolved: bool

    @model_validator(mode="after")
    def _resolved(self) -> Self:
        if self.resolved != (not self.requires_decision or bool(self.decision_ids)):
            raise ValueError("a change is resolved exactly when it needs no decision or names one")
        return self


class ValidationRequirement(Contract):
    check: Literal["structural", "support", "changes", "behavior"]
    scope: Literal["full", "affected"]
    reason: Text


class Dependency(Contract):
    element_id: Text
    dependents: list[Text] = Field(description="Published elements and Stage 3 patterns that reference the element.")


class Changeset(Contract):
    """Base revision, proposed edits with their evidence, affected mappings, decisions and what must be revalidated."""

    artifact: Literal["ontology-changeset"] = "ontology-changeset"
    format_version: Literal["ontology-changeset/1.0"] = CHANGESET_FORMAT
    base_release: Text | None = None
    base_revision: Text | None = None
    candidate_revision: Text
    sources: list[InventoryEntry]
    decisions: list[Text] = Field(default_factory=list, description="IDs of the decisions applied.")
    changes: list[Change]
    changed_elements: list[Text] = Field(
        default_factory=list, description="Changed elements, the endpoints of changed edges and what changed constraints are about.",
    )
    affected_elements: list[Text] = Field(description="Changed elements and everything that depends on them.")
    affected_patterns: list[Text] = Field(default_factory=list)
    dependencies: list[Dependency] = Field(default_factory=list)
    requirements: list[ValidationRequirement]


class UpdateManifest(Contract):
    artifact: Literal["ontology-update-manifest"] = "ontology-update-manifest"
    format_version: Literal["ontology-update-manifest/1.0"] = UPDATE_MANIFEST_FORMAT
    stage: Literal["update"] = "update"
    created_at: Text
    command: list[str]
    base_release: Text | None = None
    base_path: Text | None = None
    base_revision: Text | None = None
    revision: Text
    sources: list[InventoryEntry]
    decisions: Text | None = Field(default=None, description="decisions_id@decisions_version applied, if any.")
    seed: SeedInfo | None = None
    build: Text = Field(description="The Stage 4 build directory, relative to the candidate directory.")
    outputs: list[Text]
    counts: dict[str, int]


class ReleaseManifest(Contract):
    artifact: Literal["ontology-release-manifest"] = "ontology-release-manifest"
    format_version: Literal["ontology-release-manifest/1.0"] = RELEASE_MANIFEST_FORMAT
    release_id: Text
    created_at: Text
    command: list[str]
    base_release: Text | None = None
    revision: Text
    vocabulary_version: Text
    candidate: Text = Field(description="The candidate directory that was validated and published.")
    sources: list[InventoryEntry]
    probe_set: Text = Field(description="probe_set_id@probe_set_version that validated the release.")
    decisions: Text | None = None
    outputs: list[Text]
    counts: dict[str, int]


ELEMENT_LISTS: dict[ReleaseElementKind, tuple[str, str]] = {
    "concept": ("concepts", "concept_id"), "property": ("properties", "property_id"), "predicate": ("predicates", "predicate_id"),
    "hierarchy_edge": ("hierarchy", "edge_id"), "enumeration": ("enumerations", "enumeration_id"), "constraint": ("constraints", "constraint_id"),
}
