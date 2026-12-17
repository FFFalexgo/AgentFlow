"""The typed draft ontology: concepts, properties, predicates, hierarchy, enumeration candidates and constraints.

A draft is never a release (`status` is always `draft`). Every element resolves to source occurrences with their exact
evidence, or to a declared, versioned seed. Concrete policy claims, thresholds and calculations stay in the source KG:
a local constraint here only points at the occurrence that states it. Observed endpoint types and values are
observations; they never become a universal range, a mandatory property or a closed enumeration on their own.

Element IDs are the Stage 2 vocabulary term IDs (`term:...` or seed IDs); hierarchy edges, enumerations and constraints
get IDs derived from the elements they relate.
"""

from typing import Literal, Self

from pydantic import Field, model_validator

from ..common.base import Contract, Text
from ..kg_extraction.entity import TypedValue

from .alignment import ScopedAlias, SeedInfo
from .candidates import Count, EntityKind
from .common import DRAFT_FORMAT, EvidenceRef, InputId, OccurrenceRef

# accepted: explicit evidence or a reviewed seed decides it; proposed: in the draft but needs review.
ElementStatus = Literal["accepted", "proposed"]
# Every candidate element gets one outcome; deferred and rejected ones are listed in the review, not the draft.
Outcome = Literal["accepted", "proposed", "deferred", "rejected"]
Basis = Literal["source_occurrence", "explicit_claim", "type_hint", "stage2_decision", "seed", "observed_usage", "local_source"]
ReasonCode = Literal[
    # why an element is accepted
    "seed", "source_supported", "explicit_definition", "explicit_statement",
    # why it is only proposed
    "model_proposed", "identity_unresolved", "identity_conflict", "weak_evidence", "extractor_type_hint",
    "non_definition_claim", "incompatible_datatypes", "observed_only", "open_enumeration", "untyped_endpoint",
    "supertype_too_broad", "no_common_supertype",
    # why it is deferred
    "no_promotable_evidence", "conditional_statement", "cycle", "self_loop", "endpoint_not_in_draft",
    "unsupported_hierarchy_kind", "structural_evidence_only",
    # why it is rejected
    "structural_predicate", "role_is_not_a_kind", "parent_is_a_role", "instance_belongs_to_kg", "unresolved_claim",
    # Stage 5: a reviewer published a proposed element, or promoted a constraint to an axiom
    "review_approved", "review_promoted",
]
HierarchyRelation = Literal["subclass_of", "subproperty_of", "role_of", "part_of", "used_for"]
# Relations whose graph must be acyclic. role_of and used_for link different kinds of things.
ACYCLIC_RELATIONS: tuple[HierarchyRelation, ...] = ("subclass_of", "subproperty_of", "part_of")
ConstraintLevel = Literal["observed_pattern", "local_policy_constraint", "ontology_axiom"]
# review_decision: a Stage 5 `promote` decision. It is explicit and versioned, and behavioural validation must still pass.
Justification = Literal["observation", "local_source", "explicit_definition", "seed", "review_decision"]
AXIOM_JUSTIFICATIONS = ("seed", "explicit_definition", "review_decision")


class SeedRef(Contract):
    seed_id: Text
    seed_version: Text
    term_id: Text


class SourceSupport(Contract):
    """One source occurrence that supports an element, with the evidence the extraction resolved for it."""

    at: OccurrenceRef
    evidence: list[EvidenceRef] = Field(min_length=1)


class Provenance(Contract):
    basis: list[Basis] = Field(min_length=1)
    sources: list[SourceSupport] = Field(default_factory=list)
    seed: SeedRef | None = None
    derived_from: list[Text] = Field(default_factory=list, description="Stage 1-3 IDs: candidates, decisions, proposals, patterns.")

    @model_validator(mode="after")
    def _supported(self) -> Self:
        if not self.sources and self.seed is None:
            raise ValueError("an element needs a source occurrence or a declared seed")
        return self


class Element(Contract):
    status: ElementStatus
    reasons: list[ReasonCode] = Field(min_length=1)
    provenance: Provenance


class Concept(Element):
    concept_id: Text
    kind: Literal["class", "role"]
    label: Text
    definition: Text | None = Field(default=None, description="The text of a definition the source states about the concept.")
    definition_source: OccurrenceRef | None = None
    aliases: list[ScopedAlias] = Field(default_factory=list)
    occurrences: int = Field(ge=0)
    documents: int = Field(ge=0)


class DatatypeUse(Contract):
    """A literal kind (and unit) observed with a property; observations, not a declared range."""

    datatype: Text
    unit: Text | None = None
    occurrences: int = Field(ge=1)


class PropertyDef(Element):
    property_id: Text
    label: Text
    attribute: Text
    domain: list[Text] = Field(default_factory=list, description="Concept IDs of the observed owner types.")
    datatypes: list[DatatypeUse] = Field(default_factory=list)
    uses: list[Count] = Field(default_factory=list, description="How occurrences touch it; only stated outputs are writes.")


class Endpoint(Contract):
    """What one argument position was observed to hold, in one signature."""

    form: Literal["entity", "attribute", "literal", "none"]
    type_id: Text | None = Field(default=None, description="The concept of the endpoint; null when untyped or a literal.")
    entity_kind: EntityKind | None = None
    attribute: Text | None = None
    datatype: Text | None = None
    unit: Text | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.form == "literal") != (self.datatype is not None):
            raise ValueError("a datatype is given on, and only on, a literal endpoint")
        if self.form in ("literal", "none") and (self.type_id or self.entity_kind):
            raise ValueError("a literal or absent endpoint has no type or entity kind")
        if (self.form == "attribute") != (self.attribute is not None):
            raise ValueError("an attribute is given on, and only on, an attribute endpoint")
        return self


class Slot(Contract):
    argument: Text
    endpoint: Endpoint


class Signature(Contract):
    """One observed combination of endpoints. Incompatible combinations stay separate signatures."""

    signature_id: Text
    slots: list[Slot] = Field(min_length=1)
    occurrences: int = Field(ge=1)
    documents: int = Field(ge=1)


class ArgumentDef(Contract):
    """A named argument with its observed endpoint types; an abstraction is a proposal, never an asserted range."""

    name: Text
    observed_types: list[Count] = Field(default_factory=list, description="Concept IDs observed in this position.")
    datatypes: list[Count] = Field(default_factory=list)
    abstraction: Text | None = Field(default=None, description="The lowest common supertype through accepted edges.")
    abstraction_status: Literal["none", "proposed", "deferred"] = "none"
    abstraction_reasons: list[ReasonCode] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.abstraction is None) == (self.abstraction_status == "proposed"):
            raise ValueError("an abstraction is named exactly when it is proposed")
        return self


class PredicateDef(Element):
    """A relation (claim predicate) or an event type. Modality stays on the KG rule: it is permission, not meaning."""

    predicate_id: Text
    kind: Literal["relation", "event"]
    label: Text
    wordings: list[Count] = Field(default_factory=list)
    arguments: list[ArgumentDef] = Field(default_factory=list)
    signatures: list[Signature] = Field(default_factory=list)
    patterns: list[Text] = Field(default_factory=list, description="Stage 3 pattern IDs whose occurrences use this predicate.")

    @model_validator(mode="after")
    def _observed(self) -> Self:
        if not self.signatures and self.provenance.seed is None:
            raise ValueError("a predicate without observed signatures must come from a seed")
        return self


class HierarchyEdge(Element):
    edge_id: Text
    relation: HierarchyRelation
    child: Text
    parent: Text
    redundant: bool = Field(default=False, description="Implied by other in-draft edges; kept as direct evidence.")


class EnumerationCandidate(Element):
    """Values observed with a property. Observed values are never a closed enumeration unless a seed closes it."""

    enumeration_id: Text
    property_id: Text
    observed_values: list[Count] = Field(min_length=1)
    closed: bool = False

    @model_validator(mode="after")
    def _closure(self) -> Self:
        if self.closed and self.provenance.seed is None:
            raise ValueError("only a reviewed seed can close an enumeration")
        return self


class ConstraintSupport(Contract):
    """Support counted over the rule corpus. A denominator is eligible occurrences, never a real-world population."""

    support: int = Field(ge=0, description="Eligible occurrences that satisfy the statement.")
    eligible: int = Field(ge=0, description="Occurrences the statement is about.")
    missing: int = Field(ge=0, description="Eligible occurrences whose value is unknown (untyped, absent).")
    documents: int = Field(ge=0)
    counterexamples: list[OccurrenceRef] = Field(default_factory=list)

    @model_validator(mode="after")
    def _counts(self) -> Self:
        if self.support + self.missing + len(self.counterexamples) > self.eligible:
            raise ValueError("support, missing and counterexamples cannot exceed the eligible occurrences")
        return self


class Constraint(Element):
    constraint_id: Text
    level: ConstraintLevel
    kind: Literal["endpoint_type", "threshold", "comparison"]
    about: Text = Field(description="The predicate or property the constraint is about.")
    argument: Text | None = None
    target: Text | None = Field(default=None, description="endpoint_type: the observed concept; comparison: the compared property.")
    operator: Text | None = None
    value: TypedValue | None = None
    negated: bool = Field(default=False, description="Local constraints: the check sits under an odd number of `not` groups.")
    scope: OccurrenceRef | None = Field(default=None, description="Local constraints: the occurrence that states it.")
    justification: Justification
    support: ConstraintSupport

    @model_validator(mode="after")
    def _level(self) -> Self:
        if self.level == "ontology_axiom" and self.justification not in AXIOM_JUSTIFICATIONS:
            raise ValueError("an ontology axiom needs a seed, an explicit definition or a review decision, never sampled usage")
        if (self.level == "local_policy_constraint") != (self.scope is not None):
            raise ValueError("a local policy constraint, and only one, names the occurrence that states it")
        if (self.level == "observed_pattern") != (self.justification == "observation"):
            raise ValueError("an observed pattern, and only one, is justified by observation")
        if (self.level == "local_policy_constraint") != (self.justification == "local_source"):
            raise ValueError("a local policy constraint, and only one, is justified by its local source")
        return self


class OntologyDraft(Contract):
    """A reviewable cold-start draft. Not a release: unreviewed and proposed material is marked as such."""

    artifact: Literal["ontology-draft"] = "ontology-draft"
    format_version: Literal["ontology-draft/1.0"] = DRAFT_FORMAT
    status: Literal["draft"] = "draft"
    revision: Text = Field(description="The draft revision every mapping targets; not a release number.")
    extraction_schema_version: Literal["2.5"] = "2.5"
    vocabulary_version: Text
    seed: SeedInfo | None = None
    inputs: list[InputId] = Field(min_length=1)
    concepts: list[Concept]
    properties: list[PropertyDef]
    predicates: list[PredicateDef]
    hierarchy: list[HierarchyEdge]
    enumerations: list[EnumerationCandidate]
    constraints: list[Constraint]
