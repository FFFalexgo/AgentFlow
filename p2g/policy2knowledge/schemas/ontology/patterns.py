"""Typed structural patterns: the Stage 3 artifact.

A structure is a small typed term built from one event, claim or calculation of a 2.5 extraction. A pattern is the
restricted first-order anti-unifier of two or more structures, with typed variables and, per occurrence, the
substitution that restores the original term and the guard (conditions, branch, gates, bundles) kept as local data.
Terms are data and are never executed.

Equality of terms ignores `label`, which is display text derived from the source record the term was read from.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from ..common.base import Contract, Text
from ..kg_extraction.condition import Operator, Value
from ..kg_extraction.entity import Ref, TypedValue
from ..kg_extraction.rule import Branch

from .candidates import ConditionStatus, Context, Count, EntityKind
from .common import GENERALIZE_MANIFEST_FORMAT, PATTERNS_FORMAT, EvidenceRef, InputId, OccurrenceRef

StructureKind = Literal["event", "claim", "calculation"]
VariableForm = Literal["entity", "literal", "symbol"]


class Con(Contract):
    """A constructor application: an event, claim, calculation, expression operator, role slot or an absent optional."""

    node: Literal["con"] = "con"
    head: Text
    args: list["Term"] = Field(default_factory=list)
    label: Text | None = Field(default=None, description="The source wording of the head; display only.")


class Ent(Contract):
    """An entity of one document. `ident` is its identity: concept IDs for types and roles, document-qualified for the rest."""

    node: Literal["entity"] = "entity"
    ident: Text
    entity_kind: EntityKind
    sort: Text | None = Field(default=None, description="The vocabulary term (or candidate) of the type it is an instance or kind of.")
    label: Text | None = None


class Attr(Contract):
    node: Literal["attribute"] = "attribute"
    owner: "Term"
    attribute: Text


class Lit(Contract):
    node: Literal["literal"] = "literal"
    value: TypedValue


class Sym(Contract):
    """A source feature that is not an entity or a literal: modality, actor, polarity, a unit, a period, a qualifier."""

    node: Literal["symbol"] = "symbol"
    role: Text
    value: Text
    fixed: bool = Field(description="A fixed symbol must be equal in every occurrence; it is never replaced by a variable.")


class Var(Contract):
    node: Literal["var"] = "var"
    name: Text


Term = Annotated[Con | Ent | Attr | Lit | Sym | Var, Field(discriminator="node")]
Con.model_rebuild()
Attr.model_rebuild()


class GuardCondition(Contract):
    """One atomic check an occurrence is conditioned on, as the extraction states it. IDs are local to the occurrence's input."""

    condition_id: Text
    subject: Text
    operator: Operator
    value: Value = None
    subject_ref: Ref | None = None
    typed_value: TypedValue | None = None
    value_ref: Ref | None = None
    quantifier: Literal["each", "any"] | None = None
    period: Text | None = None


class Cond(Contract):
    """A condition expression: `leaf` names a check; `all`, `any` and `not` combine children (not has exactly one)."""

    op: Literal["leaf", "all", "any", "not"]
    condition_id: Text | None = None
    children: list["Cond"] = Field(default_factory=list)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.op == "leaf") != (self.condition_id is not None) or (self.op == "leaf" and self.children):
            raise ValueError("a leaf names a condition and has no children; a group has children and no condition")
        if self.op in ("all", "any") and len(self.children) < 2 or self.op == "not" and len(self.children) != 1:
            raise ValueError(f"{self.op} has the wrong number of children")
        return self


Cond.model_rebuild()


class Guard(Contract):
    """What governs one occurrence. Never generalized: a guard on one occurrence is not a guard on the pattern."""

    context: Context
    condition: Cond | None = None
    conditions: list[GuardCondition] = Field(default_factory=list)


class Binding(Contract):
    variable: Text
    term: Term


class PatternOccurrence(Contract):
    at: OccurrenceRef
    owner_kind: Literal["rule", "claim", "calculation"]
    original: Term = Field(description="The structure as read from the extraction; the substitution applied to the body must give it back.")
    substitution: list[Binding]
    guard: Guard
    evidence: list[EvidenceRef] = Field(min_length=1)
    term_id: Text | None = Field(default=None, description="The aligned event-type or relation term of the occurrence, when mapped.")


class Variable(Contract):
    name: Text
    form: VariableForm
    sort: Text | None = Field(default=None, description="The common type of every binding; null when none is supported (see `requirement`).")
    entity_kind: EntityKind | None = None
    requirement: Text | None = Field(default=None, description="Why the type is missing or partly known; the variable then needs review.")


class Support(Contract):
    occurrences: int = Field(ge=1)
    documents: int = Field(ge=1)
    per_document: list[Count]


PatternReason = Literal["untyped_variable", "term_needs_review"]


class Pattern(Contract):
    pattern_id: Text
    kind: StructureKind
    head: Text
    generalized: bool = Field(description="False in bypass mode, or when the structure is its own pattern.")
    body: Term
    variables: list[Variable]
    occurrences: list[PatternOccurrence] = Field(min_length=1)
    support: Support
    review: Literal["auto", "needs_review"]
    review_reasons: list[PatternReason] = Field(default_factory=list)
    term_ids: list[Text] = Field(default_factory=list, description="Aligned vocabulary terms the pattern relies on.")


AbstentionCode = Literal[
    "one_off", "fixed_mismatch", "incompatible_structure", "incompatible_sort", "incompatible_unit",
    "alternation_mismatch", "round_trip_failed", "unresolved_claim_excluded", "rule_without_event",
]


class Abstention(Contract):
    """A structure that was not generalized, with the first difference that stopped it."""

    abstention_id: Text
    code: AbstentionCode
    kind: StructureKind
    at: OccurrenceRef
    against: OccurrenceRef | None = Field(default=None, description="The structure it failed to unify with.")
    path: Text | None = Field(default=None, description="Where in the term the first difference lies.")
    message: Text


class PatternsFile(Contract):
    artifact: Literal["ontology-patterns"] = "ontology-patterns"
    format_version: Literal["ontology-patterns/1.0"] = PATTERNS_FORMAT
    mode: Literal["anti_unification", "none"]
    extraction_schema_version: Literal["2.5"] = "2.5"
    vocabulary_version: Text
    inputs: list[InputId] = Field(min_length=1)
    patterns: list[Pattern]
    abstentions: list[Abstention]


class GeneralizeManifest(Contract):
    artifact: Literal["ontology-generalize-manifest"] = "ontology-generalize-manifest"
    format_version: Literal["ontology-generalize-manifest/1.0"] = GENERALIZE_MANIFEST_FORMAT
    stage: Literal["generalize"] = "generalize"
    created_at: Text
    command: list[str]
    profiles: Text
    alignment: Text
    mode: Literal["anti_unification", "none"]
    inputs: list[InputId]
    outputs: list[Text]
    counts: dict[str, int]
