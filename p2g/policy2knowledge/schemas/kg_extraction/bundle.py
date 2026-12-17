"""Scopes and semantic bundles (requirements, alternatives, exceptions, applicability limits)."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ..common.base import Contract, ScopeId, Text
from .entity import EntityId
from ..common.source import Evidence


BundleId = Annotated[str, StringConstraints(pattern=r"^B_L\d{4,}_\d{2,}$")]
# A bundle composes rules, conditions, claims and other bundles.
MemberId = Annotated[str, StringConstraints(pattern=r"^(?:R_L\d{4,}_\d{2,}(?:_inf)?|C_\d{4,}_\d{2,}|CL_L\d{4,}_\d{2,}|B_L\d{4,}_\d{2,})$")]
LOGICAL_OPERATORS = ("all", "any", "exactly_one", "at_least", "at_most", "not")


class Scope(Contract):
    scope_id: ScopeId
    kind: Literal["document", "section", "product", "jurisdiction", "effective_period", "entity", "alternative", "event"]
    label: Text
    value: Text | None = Field(default=None, description="The scoping value in source words, e.g. Quebec residents.")
    parent_id: ScopeId | None = None
    entity_id: EntityId | None = Field(default=None, description="kind entity only: the entity scoped to.")
    variables: list[EntityId] = Field(default_factory=list, description="Variables this scope declares.")
    evidence: list[Evidence] = Field(min_length=1)

    @property
    def lines(self) -> list[int]:
        return [e.line for e in self.evidence]

    @model_validator(mode="after")
    def _entity(self) -> Self:
        if (self.kind == "entity") != (self.entity_id is not None):
            raise ValueError("entity_id is required on, and only on, an entity scope")
        return self


class Bundle(Contract):
    """Statements that must be read together: requirements, alternatives, an exception or an applicability limit."""

    bundle_id: BundleId
    kind: Literal["requirements", "alternatives", "exception", "applicability"] = Field(
        description="requirements: independent items read together; alternatives: a choice between permitted "
                    "actions, documents or paths; exception: members change targets; applicability: members "
                    "restrict when targets apply.",
    )
    operator: Literal["all", "any", "exactly_one", "at_least", "at_most", "not"]
    count: int | None = Field(default=None, ge=1, description="at_least / at_most only.")
    members: list[MemberId] = Field(min_length=1)
    targets: list[MemberId] = Field(default_factory=list, description="exception and applicability only: what they change.")
    scope_id: ScopeId | None = None
    label: Text | None = None
    evidence: list[Evidence] = Field(min_length=1)

    @property
    def lines(self) -> list[int]:
        return [e.line for e in self.evidence]

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.operator in ("at_least", "at_most")) != (self.count is not None):
            raise ValueError("count is required on, and only on, at_least and at_most")
        if self.operator == "not" and len(self.members) != 1:
            raise ValueError("not takes exactly one member")
        if self.operator in ("any", "exactly_one", "at_least", "at_most") and len(self.members) < 2:
            raise ValueError(f"{self.operator} needs at least 2 members")
        if self.operator == "all" and self.kind in ("requirements", "alternatives") and len(self.members) < 2:
            raise ValueError("a requirements or alternatives bundle needs at least 2 members")
        if self.count is not None and self.count > len(self.members):
            raise ValueError("count exceeds the number of members")
        if self.kind == "alternatives" and self.operator in ("all", "not"):
            raise ValueError("alternatives are a choice: use any, exactly_one, at_least or at_most")
        if (self.kind in ("exception", "applicability")) != bool(self.targets):
            raise ValueError("targets are required on, and only on, an exception or applicability bundle")
        if len(set(self.members)) != len(self.members) or len(set(self.targets)) != len(self.targets):
            raise ValueError("members and targets must be distinct")
        return self
