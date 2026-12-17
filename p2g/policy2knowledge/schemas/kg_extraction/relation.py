"""Relations between rules and information."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ..common.base import Contract, OriginalLines
from .condition import ConditionId
from .information import InformationId
from .rule import Branch, RuleId


RelationId = Annotated[str, StringConstraints(pattern=r"^E_L\d{4,}_\d{2,}$")]
OrderType = Literal["sequential", "conditional"]
InformationRelationType = Literal["defines", "exemplifies", "results_from", "context"]
# Information kinds that may start each information relation.
SOURCE_KINDS: dict[str, tuple[str, ...]] = {
    "defines": ("definition",), "exemplifies": ("example",),
    "results_from": ("definition", "context"), "context": ("definition", "context"),
}


class OrderedRelation(Contract):
    """`from` happens before `to` (sequential) or its outcome gates `to` (conditional)."""

    relation_id: RelationId
    type: OrderType
    from_: RuleId = Field(alias="from")
    to: RuleId
    via_condition: ConditionId | None = None
    branch: Branch | None = None
    original_line: OriginalLines

    @model_validator(mode="after")
    def _branch(self) -> Self:
        if self.type == "sequential" and self.branch is not None:
            raise ValueError("branch is only allowed on conditional relations")
        return self


class ParallelGroup(Contract):
    """Rules that apply together with no order between them."""

    relation_id: RelationId
    type: Literal["parallel"]
    members: list[RuleId]
    original_line: OriginalLines


def information_relation_error(type_: str, to: str) -> str | None:
    """results_from links an outcome to the rule causing it and context informs a rule, so both end at a rule."""
    if type_ == "results_from" and not to.startswith("R_"):
        return f"results_from must end at the rule that causes the outcome; {to} is not a rule"
    if type_ == "context" and not to.startswith("R_"):
        return f"context must end at a rule it informs; {to} is not a rule"
    return None


class InformationRelation(Contract):
    """Information that defines, exemplifies or gives context to an item, or states an outcome a rule causes."""

    relation_id: RelationId
    type: InformationRelationType
    from_: InformationId = Field(alias="from")
    to: RuleId | InformationId
    original_line: OriginalLines

    @model_validator(mode="after")
    def _target(self) -> Self:
        if error := information_relation_error(self.type, self.to):
            raise ValueError(error)
        return self


Relation = Annotated[OrderedRelation | ParallelGroup | InformationRelation, Field(discriminator="type")]
