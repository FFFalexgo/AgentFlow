"""Candidate profiles: what the extraction says about types, roles, properties, relations, events and values.

A candidate is a normalized key plus every observation of it. An observation is one occurrence in one
document, bound to its own scope chain, condition expression, branch, gates and bundles, and to its evidence.
A candidate is not an ontology term: nothing here is accepted, merged or generalized.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from ..common.base import Contract, Text
from ..kg_extraction.entity import TypedValue
from ..kg_extraction.rule import Action, Branch

from .common import EvidenceRef, OccurrenceRef


EntityKind = Literal["instance", "variable", "type_reference", "role"]
OwnerKind = Literal["rule", "claim", "calculation", "condition", "entity", "bundle", "scope"]
# How an attribute is touched. Only calculation_output and action_output state a write, and only because the
# extraction states them (a calculation's output; a participant in the `output` role). A mention is never a write.
AttributeUse = Literal[
    "condition_read", "condition_compared", "action_input", "action_output",
    "calculation_input", "calculation_output", "claim_subject", "claim_object",
]
ValueUse = Literal["condition_value", "claim_subject", "claim_object", "participant", "expression_operand"]
EntityUseKind = Literal[
    "claim_subject", "claim_object", "participant", "condition_subject", "condition_value",
    "calculation_input", "calculation_output", "scope_entity",
]
Exclusion = Literal["unresolved_claim"]
BundleKind = Literal["requirements", "alternatives", "exception", "applicability"]
BundleOperator = Literal["all", "any", "exactly_one", "at_least", "at_most", "not"]
ClaimType = Literal["definition", "rule", "assertion"]
ConditionStatus = Literal["unconditional", "conditional", "unresolved"]


class Count(Contract):
    label: Text
    count: int = Field(ge=1)


class TermRef(Contract):
    """An operand as the extraction states it: an entity, an attribute of one, or a literal."""

    form: Literal["entity", "attribute", "literal"]
    entity: OccurrenceRef | None = None
    entity_kind: EntityKind | None = None
    label: Text | None = None
    type_keys: list[Text] = Field(default_factory=list, description="Types the entity belongs to; empty when untyped.")
    attribute: Text | None = None
    literal: TypedValue | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.form == "literal") != (self.literal is not None):
            raise ValueError("literal is required on, and only on, a literal term")
        if (self.form == "literal") == (self.entity is not None):
            raise ValueError("an entity or attribute term names its entity; a literal does not")
        if (self.form == "attribute") != (self.attribute is not None):
            raise ValueError("attribute is required on, and only on, an attribute term")
        return self


class Gate(Contract):
    """A conditional relation on a path to a rule. Sequential relations are walked through, never listed."""

    condition: Text | None = None
    branch: Branch
    relation: Text


class BundleMembership(Contract):
    bundle: Text
    kind: BundleKind
    operator: BundleOperator
    role: Literal["member", "target"]
    count: int | None = None


class Context(Contract):
    """What governs one occurrence, recoverable without enumerating execution paths. IDs are local to `owner.input_id`."""

    owner: OccurrenceRef
    owner_kind: OwnerKind
    scope_ids: list[Text] = Field(default_factory=list, description="The owner's scope, then its parents.")
    condition_ids: list[Text] = Field(default_factory=list, description="Leaves of the owner's own condition expression.")
    branch: Branch | None = None
    condition_status: ConditionStatus | None = None
    gates: list[Gate] = Field(default_factory=list)
    bundles: list[BundleMembership] = Field(default_factory=list)


class Observation(Contract):
    at: OccurrenceRef
    context: Context
    evidence: list[EvidenceRef] = Field(min_length=1)
    promotable: bool = True
    exclusion: Exclusion | None = Field(default=None, description="Why the occurrence must not be promoted automatically.")

    @model_validator(mode="after")
    def _promotable(self) -> Self:
        if self.promotable != (self.exclusion is None):
            raise ValueError("an occurrence is promotable exactly when it has no exclusion")
        return self


class EntityUse(Contract):
    """A reverse reference: where an entity is used, and how."""

    kind: EntityUseKind
    at: OccurrenceRef
    label: Text | None = Field(default=None, description="The predicate, role or operator of the use.")
    attribute: Text | None = None


class TypeObservation(Observation):
    via: Literal["declaration", "type_hint"]
    entity: TermRef
    type_hint: Text | None = None
    uses: list[EntityUse] = Field(default_factory=list)


class RoleObservation(Observation):
    via: Literal["declaration", "played"]
    role: TermRef
    participant_role: Text | None = Field(default=None, description="The event role through which the role entity is named.")
    predicate: Text | None = None
    players: list[TermRef] = Field(default_factory=list, description="The other participants of the same event.")


class PropertyObservation(Observation):
    use: AttributeUse
    attribute: TermRef
    counterpart: TermRef | None = None
    operator: Text | None = None
    quantifier: Literal["each", "any"] | None = None
    period: Text | None = None
    unit: Text | None = None
    negated: bool = Field(default=False, description="An odd number of `not` groups lie above the use.")


class RelationObservation(Observation):
    subject: TermRef
    object: TermRef | None = None
    claim_type: ClaimType
    source_predicate: Text | None = None
    period: Text | None = None


class EventParticipant(Contract):
    role: Text
    target: TermRef
    qualifiers: list[Text] = Field(default_factory=list)
    evidence: EvidenceRef | None = None


class EventObservation(Observation):
    action: Action
    negated: bool = False
    temporal: Text | None = None
    source_text: Text | None = None
    participants: list[EventParticipant] = Field(min_length=1)


class ValueObservation(Observation):
    use: ValueUse
    value: TypedValue
    used_with: TermRef | None = None
    operator: Text | None = None


class Stats(Contract):
    """Three counts that are never merged: occurrences, distinct documents, and distinct/repeated statements."""

    occurrences: int = Field(ge=1)
    promotable_occurrences: int = Field(ge=0)
    documents: int = Field(ge=1)
    statements: int = Field(ge=1, description="Distinct (document, source line) pairs cited as evidence.")
    repeated_statements: int = Field(ge=0, description="Statements whose line text repeats another cited line of the same candidate.")


class ArgumentSignature(Contract):
    form: Literal["entity", "attribute", "literal", "none"]
    entity_kind: EntityKind | None = None
    type_keys: list[Text] = Field(default_factory=list)
    literal_kind: Text | None = None


class RelationSignature(Contract):
    subject: ArgumentSignature
    object: ArgumentSignature
    count: int = Field(ge=1)


class RoleSignature(Contract):
    role: Text
    count: int = Field(ge=1)
    type_keys: list[Count] = Field(default_factory=list)


class CandidateBase(Contract):
    candidate_id: Text
    key: Text
    label: Text
    surface_forms: list[Count]
    aliases: list[Count] = Field(default_factory=list, description="Only aliases the extraction states explicitly.")
    stats: Stats


class TypeCandidate(CandidateBase):
    kind: Literal["type"]
    type_hints: list[Count] = Field(default_factory=list, description="Hints stated on the entities that declare this type.")
    outgoing_predicates: list[Count] = Field(default_factory=list)
    incoming_predicates: list[Count] = Field(default_factory=list)
    participant_roles: list[Count] = Field(default_factory=list)
    attributes: list[Count] = Field(default_factory=list)
    units: list[Count] = Field(default_factory=list)
    observations: list[TypeObservation]


class RoleCandidate(CandidateBase):
    kind: Literal["role"]
    qualifies: list[Count] = Field(default_factory=list, description="Type hints stated on the role: what it is a role of.")
    observations: list[RoleObservation]


class PropertyCandidate(CandidateBase):
    kind: Literal["property"]
    owner_type: Text | None = Field(default=None, description="Type key of the entity the attribute belongs to; null when untyped.")
    attribute: Text
    uses: list[Count]
    units: list[Count] = Field(default_factory=list)
    observations: list[PropertyObservation]


class RelationCandidate(CandidateBase):
    kind: Literal["relation"]
    source_wordings: list[Count] = Field(default_factory=list)
    signatures: list[RelationSignature]
    observations: list[RelationObservation]


class EventTypeCandidate(CandidateBase):
    kind: Literal["event_type"]
    source_wordings: list[Count] = Field(default_factory=list)
    modalities: list[Count]
    roles: list[RoleSignature]
    observations: list[EventObservation]


class ValueCandidate(CandidateBase):
    kind: Literal["value"]
    value_kind: Text
    value: Text
    unit: Text | None = None
    observations: list[ValueObservation]


Candidate = Annotated[
    TypeCandidate | RoleCandidate | PropertyCandidate | RelationCandidate | EventTypeCandidate | ValueCandidate,
    Field(discriminator="kind"),
]
