"""Model-facing contract of semantic adjudication: one candidate pair per request, strict typed reply."""

from typing import Literal, Self

from pydantic import Field, JsonValue, model_validator

from ..common.base import Contract, Text

from .alignment import ItemRef, Relation, TermKind

ALIGN_PROTOCOL_VERSION = "alignment/1.0"


class Excerpt(Contract):
    evidence_id: Text
    line: int = Field(ge=1)
    mention: Text | None = None
    text: str | None = Field(default=None, description="The cited source line, when the extraction carries it.")


class ItemContext(Contract):
    ref: ItemRef
    kind: TermKind
    label: Text
    aliases: list[Text] = Field(default_factory=list)
    definition: Text | None = None
    uses: dict[str, list[Text]] = Field(default_factory=dict, description="Predicates, roles, attributes, type hints, units.")
    excerpts: list[Excerpt]


class AdjudicationRequest(Contract):
    protocol_version: Literal["alignment/1.0"] = ALIGN_PROTOCOL_VERSION
    phase: Literal["align"] = "align"
    instructions: Text
    pair_id: Text
    allowed_relations: list[Relation]
    a: ItemContext
    b: ItemContext
    response_schema: dict[str, JsonValue]


class AdjudicationResponse(Contract):
    """`relation` is read as `a relation b`; for role_of, `role` names the side that is the role of the other."""

    pair_id: Text
    relation: Relation
    role: Literal["a", "b"] | None = None
    evidence_ids: list[Text] = Field(default_factory=list, description="Only IDs of the supplied excerpts.")
    rationale: Text | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.relation == "role_of") != (self.role is not None):
            raise ValueError("role is required on, and only on, a role_of reply")
        return self
