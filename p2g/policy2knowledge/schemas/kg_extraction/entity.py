"""Entities, typed values and attribute references (document-local; no cross-document identity)."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ..common.base import Contract, ScopeId, Text
from ..common.source import Evidence


EntityId = Annotated[str, StringConstraints(pattern=r"^ENT_L\d{4,}_\d{2,}$")]

CORE_ROLES = (
    "agent", "object", "source", "target", "input", "output", "instrument", "purpose", "beneficiary",
    "document_role",
)
# A role outside the core vocabulary needs the explicit x_ prefix, so it is never mistaken for a core role.
Role = Annotated[str, StringConstraints(pattern=r"^(?:" + "|".join(CORE_ROLES) + r"|x_[a-z][a-z0-9_]*)$")]
# Roles that name a participant in the world: they cannot be a bare literal.
ENTITY_ROLES = ("agent", "source", "target", "beneficiary", "instrument", "document_role")


class AttributeRef(Contract):
    entity_id: EntityId
    attribute: Text


class TypedValue(Contract):
    """A literal. `quantity` carries a unit; `enumeration` is one value or a set of values."""

    kind: Literal["quantity", "number", "string", "boolean", "date", "enumeration"]
    value: str | int | float | bool | None = None
    values: list[Text] | None = Field(default=None, min_length=1)
    unit: Text | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        numeric = isinstance(self.value, (int, float)) and not isinstance(self.value, bool)
        if self.values is not None and self.kind != "enumeration":
            raise ValueError("values is only allowed on an enumeration")
        if self.unit is not None and self.kind != "quantity":
            raise ValueError("unit is only allowed on a quantity")
        if self.kind in ("quantity", "number") and not numeric:
            raise ValueError(f"a {self.kind} needs a numeric value")
        if self.kind == "quantity" and self.unit is None:
            raise ValueError("a quantity needs a unit")
        if self.kind in ("string", "date") and not (isinstance(self.value, str) and self.value.strip()):
            raise ValueError(f"a {self.kind} needs a non-empty text value")
        if self.kind == "boolean" and not isinstance(self.value, bool):
            raise ValueError("a boolean needs a true/false value")
        if self.kind == "enumeration" and (self.value is None) == (self.values is None):
            raise ValueError("an enumeration needs exactly one of value or values")
        if self.kind == "enumeration" and self.value is not None and not isinstance(self.value, str):
            raise ValueError("an enumeration value is text")
        return self


# A reference to something in the document (entity, entity attribute) or a literal.
Operand = EntityId | AttributeRef | TypedValue
Ref = EntityId | AttributeRef


class Entity(Contract):
    entity_id: EntityId
    label: Text = Field(description="Source terminology.")
    kind: Literal["instance", "variable", "type_reference", "role"] = Field(
        description="instance: a concrete thing; variable: stands for any/each of a type; "
                    "type_reference: the domain type itself; role: a part played, e.g. Primary Document.",
    )
    type_hint: Text | None = Field(default=None, description="A type the source supports, e.g. Document.")
    aliases: list[Text] = Field(default_factory=list, description="Only aliases the source states, e.g. NOA.")
    ranges_over: list[EntityId] = Field(default_factory=list, description="A variable only: the entities it binds to.")
    scope_id: ScopeId | None = None
    evidence: list[Evidence] = Field(min_length=1)

    @property
    def lines(self) -> list[int]:
        return [e.line for e in self.evidence]
