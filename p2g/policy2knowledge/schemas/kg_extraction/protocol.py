"""Model-facing request/response contracts (protocol 2.5).

These are what the model reads and writes; the persisted artifacts are in the other schema modules.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, JsonValue, model_validator

from ..common.base import Contract, ScopeId, Text
from .bundle import Bundle, Scope
from .condition import Condition, ConditionId, ConditionTree
from .entity import Entity
from .information import Calculation, Claim, InformationId, InformationKind
from .issue import IssueId, IssueKind, ItemId
from .relation import InformationRelationType, OrderType, RelationId, information_relation_error
from .rule import Action, Branch, Event, RuleId, is_inferred, rule_shape_error
from ..common.source import Heading, Unit


PROTOCOL_VERSION = "2.5"
Lines = Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1)]


class ProposedRule(Contract):
    rule_id: RuleId
    condition: ConditionTree | None
    branch: Branch | None = Field(
        description="yes: applies when condition holds; no: when it fails. null exactly when condition is null.",
    )
    action: Action
    event: Event | None = Field(default=None, description="What the action means (SEMANTICS); null on an inferred rule.")
    scope_id: ScopeId | None = None
    lines: Lines = Field(description="Action statement line(s) first, then every line stating its conditions or inherited context.")

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.condition is not None and self.branch is None:
            raise ValueError("A rule with a condition needs branch yes or no")
        if error := rule_shape_error(self.rule_id, self.condition, self.branch, self.action):
            raise ValueError(error)
        if is_inferred(self.rule_id) and (self.event is not None or self.scope_id is not None):
            raise ValueError(f"{self.rule_id} is inferred, so it holds no source-supported semantics")
        return self


class ProposedInformation(Contract):
    information_id: InformationId
    kind: InformationKind
    text: Text
    claims: list[Claim] = Field(default_factory=list)
    calculations: list[Calculation] = Field(default_factory=list)
    lines: Lines


class ProposedIssue(Contract):
    issue_id: IssueId
    kind: IssueKind
    description: Text
    item_ids: list[ItemId]
    lines: Lines


class ProposedOrderedRelation(Contract):
    relation_id: RelationId
    type: OrderType
    from_: RuleId = Field(alias="from")
    to: RuleId
    via_condition: ConditionId | None = Field(
        default=None, description="conditional only (required): the condition in to's condition that from's outcome decides.",
    )
    branch: Branch | None = Field(
        default=None, description="conditional only (required): the outcome of via_condition that leads to to; equals to's branch.",
    )
    lines: Lines = Field(description="Line(s) stating the relation, first line first.")

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.from_ == self.to:
            raise ValueError("A relation cannot link an item to itself")
        if self.type == "sequential" and (self.via_condition is not None or self.branch is not None):
            raise ValueError("via_condition and branch are only allowed on conditional relations")
        if self.type == "conditional" and (self.via_condition is None or self.branch is None):
            raise ValueError("A conditional relation needs via_condition and branch")
        return self


class ProposedParallelGroup(Contract):
    relation_id: RelationId
    type: Literal["parallel"]
    members: list[RuleId] = Field(min_length=2)
    lines: Lines

    @model_validator(mode="after")
    def _distinct(self) -> Self:
        if len(set(self.members)) != len(self.members):
            raise ValueError("Parallel members must be distinct")
        return self


class ProposedInformationRelation(Contract):
    relation_id: RelationId
    type: InformationRelationType
    from_: InformationId = Field(alias="from")
    to: RuleId | InformationId
    lines: Lines

    @model_validator(mode="after")
    def _not_self(self) -> Self:
        if self.from_ == self.to:
            raise ValueError("A relation cannot link an item to itself")
        if error := information_relation_error(self.type, self.to):
            raise ValueError(error)
        return self


RELATIONS = (ProposedOrderedRelation, ProposedParallelGroup, ProposedInformationRelation)
ProposedRelation = Annotated[
    ProposedOrderedRelation | ProposedParallelGroup | ProposedInformationRelation,
    Field(discriminator="type"),
]
Item = (
    Condition | ProposedRule | ProposedInformation | ProposedIssue
    | ProposedOrderedRelation | ProposedParallelGroup | ProposedInformationRelation
    | Entity | Scope | Bundle
)
ItemKind = Literal["conditions", "rules", "information", "issues", "relations", "entities", "scopes", "bundles"]
# The five kinds every reply must carry; the semantic kinds may be left out.
REQUIRED_KINDS = ("conditions", "rules", "information", "issues", "relations")


def endpoints(relation: ProposedOrderedRelation | ProposedParallelGroup | ProposedInformationRelation) -> list[str]:
    """Item IDs a relation links."""
    if isinstance(relation, ProposedParallelGroup):
        return list(relation.members)
    return [relation.from_, relation.to]


CONTRACTS: dict[ItemKind, type[Contract] | tuple[type[Contract], ...]] = {
    "conditions": Condition, "rules": ProposedRule,
    "information": ProposedInformation, "issues": ProposedIssue, "relations": RELATIONS,
    "entities": Entity, "scopes": Scope, "bundles": Bundle,
}
ID_FIELDS: dict[ItemKind, str] = {
    "conditions": "condition_id", "rules": "rule_id",
    "information": "information_id", "issues": "issue_id", "relations": "relation_id",
    "entities": "entity_id", "scopes": "scope_id", "bundles": "bundle_id",
}


def kind_of(item: Item) -> ItemKind:
    return next(kind for kind, contract in CONTRACTS.items() if isinstance(item, contract))


def item_id(item: Item) -> str:
    return getattr(item, ID_FIELDS[kind_of(item)])


class Batch(Contract):
    conditions: list[Condition]
    rules: list[ProposedRule]
    information: list[ProposedInformation]
    issues: list[ProposedIssue]
    relations: list[ProposedRelation]
    entities: list[Entity] = Field(default_factory=list)
    scopes: list[Scope] = Field(default_factory=list)
    bundles: list[Bundle] = Field(default_factory=list)


class Problem(Contract):
    problem_id: str
    kind: ItemKind
    original: JsonValue
    error: str


class Replace(Contract):
    kind: Literal["replace"]
    problem_id: str
    item: Item


class Drop(Contract):
    kind: Literal["discard"]
    problem_id: str
    reason: Text


Correction = Annotated[Replace | Drop, Field(discriminator="kind")]


class Repair(Contract):
    corrections: list[Correction]
    additions: Batch


class DiscardItem(Contract):
    item_id: str
    reason: Text


class Patch(Contract):
    upsert: Batch
    discard: list[DiscardItem]


class LineRange(Contract):
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class NumberedLine(Contract):
    line: int
    text: str


class Request(Contract):
    protocol_version: Literal["2.5"] = PROTOCOL_VERSION
    phase: Literal["extract", "repair", "reconcile"]
    instructions: Text
    source_lines: list[NumberedLine]
    outline: list[Heading]
    units: list[Unit]
    focus: LineRange | None
    known_items: Batch
    failed_items: list[Problem]
    uncovered_lines: list[int]
    response_schema: dict[str, JsonValue]


class Reply(Contract):
    """Raw JSON text returned by the model, with usage when the provider reports it.

    `error` marks a billed but unusable reply (e.g. truncated); the run records it, then fails.
    """

    text: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    error: str | None = None
