"""Output contracts (schema 2.4): rules, condition registry, information, issues, relations, manifest."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from .source import Contract, SourceManifest


SCHEMA_VERSION = "2.4"
# 2.3 results still load: every field 2.4 added is optional in the output contracts.
READABLE_SCHEMA_VERSIONS = ("2.3", "2.4")
SchemaVersion = Literal["2.3", "2.4"]
Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
# The `_inf` suffix marks an inferred "do nothing" rule for a branch the source leaves unstated.
INFERRED_SUFFIX = "_inf"
RuleId = Annotated[str, StringConstraints(pattern=r"^R_L\d{4,}_\d{2,}(_inf)?$")]
ConditionId = Annotated[str, StringConstraints(pattern=r"^C_\d{4,}_\d{2,}$")]
InformationId = Annotated[str, StringConstraints(pattern=r"^I_L\d{4,}_\d{2,}$")]
IssueId = Annotated[str, StringConstraints(pattern=r"^Q_L\d{4,}_\d{2,}$")]
RelationId = Annotated[str, StringConstraints(pattern=r"^E_L\d{4,}_\d{2,}$")]
ItemId = RuleId | InformationId | IssueId

Operator = Literal[
    "equal", "not_equal",
    "greater_than", "greater_than_or_equal", "less_than", "less_than_or_equal",
    "one_of", "not_one_of",
    "exists", "not_exists",
]
Value = str | int | float | bool | list[str] | None
Actor = Literal["agent", "user", "system"]
Modality = Literal["must", "must_not", "should", "should_not", "may"]
# yes: the rule applies when its condition holds; no: when it fails.
Branch = Literal["yes", "no"]
# definition: needed to apply a rule; example: an instance; context: background not needed to apply any rule.
# A stated outcome ("when A happens, B will happen") is definition or context information, not a rule.
InformationKind = Literal["definition", "example", "context"]
# "uncovered" is reserved for lines no item accounts for; code creates those issues.
IssueKind = Literal["ambiguity", "missing_reference", "conflict", "uncovered"]
OrderType = Literal["sequential", "conditional"]
InformationRelationType = Literal["defines", "exemplifies", "results_from", "context"]
# Information kinds that may start each information relation.
SOURCE_KINDS: dict[str, tuple[str, ...]] = {
    "defines": ("definition",), "exemplifies": ("example",),
    "results_from": ("definition", "context"), "context": ("definition", "context"),
}
OriginalLines = dict[str, str]


class Condition(Contract):
    """One atomic check: `subject operator value`."""

    condition_id: ConditionId
    subject: Text
    operator: Operator
    value: Value

    @model_validator(mode="after")
    def _value_fits_operator(self) -> Self:
        value, operator = self.value, self.operator
        if operator in ("exists", "not_exists"):
            fits = value is None
        elif operator in ("one_of", "not_one_of"):
            fits = isinstance(value, list) and len(value) > 0
        elif operator in ("equal", "not_equal"):
            fits = value is not None and not isinstance(value, list)
        else:
            fits = isinstance(value, (str, int, float)) and not isinstance(value, bool)
        if not fits:
            raise ValueError(f"value {value!r} does not fit operator {operator}")
        return self

    def key(self) -> tuple[str, str, str]:
        """Identity used to merge duplicate registrations."""
        value = self.value.casefold() if isinstance(self.value, str) else repr(self.value)
        return self.subject.strip().casefold(), self.operator, value


class AllOf(Contract):
    all_: list["ConditionTree"] = Field(alias="all", min_length=2)


class AnyOf(Contract):
    any_: list["ConditionTree"] = Field(alias="any", min_length=2)


class NotOf(Contract):
    not_: "ConditionTree" = Field(alias="not")


# A leaf is a condition ID; groups are single-key objects: {"all": [...]}, {"any": [...]}, {"not": ...}.
ConditionTree = ConditionId | AllOf | AnyOf | NotOf
AllOf.model_rebuild()
AnyOf.model_rebuild()
NotOf.model_rebuild()


def condition_ids(tree: ConditionTree | None) -> list[str]:
    if tree is None:
        return []
    if isinstance(tree, str):
        return [tree]
    if isinstance(tree, NotOf):
        return condition_ids(tree.not_)
    children = tree.all_ if isinstance(tree, AllOf) else tree.any_
    return [leaf for child in children for leaf in condition_ids(child)]


def rename_conditions(tree: ConditionTree | None, mapping: dict[str, str]) -> ConditionTree | None:
    if tree is None:
        return None
    if isinstance(tree, str):
        return mapping.get(tree, tree)
    if isinstance(tree, NotOf):
        return NotOf.model_validate({"not": rename_conditions(tree.not_, mapping)})
    if isinstance(tree, AllOf):
        return AllOf.model_validate({"all": [rename_conditions(c, mapping) for c in tree.all_]})
    return AnyOf.model_validate({"any": [rename_conditions(c, mapping) for c in tree.any_]})


class Action(Contract):
    actor: Actor
    modality: Modality
    do: Text


def is_inferred(rule_id: str) -> bool:
    return rule_id.endswith(INFERRED_SUFFIX)


def rule_shape_error(rule_id: str, condition: ConditionTree | None, branch: str | None, action: Action) -> str | None:
    """A branch needs a condition; an inferred rule is only "do nothing" on one branch of a check."""
    if branch is not None and condition is None:
        return "branch is only allowed on a rule with a condition"
    if is_inferred(rule_id):
        if condition is None or branch is None:
            return f"{rule_id} is inferred, so it needs the condition and branch it fills"
        if (action.actor, action.modality, action.do.strip().casefold()) != ("agent", "should", "do nothing"):
            return f"{rule_id} is inferred, so its action must be agent / should / 'do nothing'"
    return None


class Rule(Contract):
    rule_id: RuleId
    original_line: OriginalLines
    condition: ConditionTree | None
    # Omitted from the file when absent; a 2.3 rule with a condition and no branch means "yes".
    branch: Branch | None = None
    action: Action

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if error := rule_shape_error(self.rule_id, self.condition, self.branch, self.action):
            raise ValueError(error)
        return self


class Information(Contract):
    information_id: InformationId
    kind: InformationKind
    text: Text
    original_line: OriginalLines


class Issue(Contract):
    issue_id: IssueId
    kind: IssueKind
    description: Text
    item_ids: list[ItemId]
    original_line: OriginalLines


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


class Result(Contract):
    rules: list[Rule]
    conditions: list[Condition]
    information: list[Information]
    issues: list[Issue]
    relations: list[Relation]


class Call(Contract):
    phase: Literal["extract", "repair", "reconcile"]
    lines: str | None
    seconds: float = Field(ge=0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None


class Discarded(Contract):
    item_id: str
    phase: Literal["extract", "repair", "reconcile"]
    reason: Text


class Failure(Contract):
    stage: str
    error_type: str
    message: str


class RunManifest(Contract):
    schema_version: SchemaVersion = SCHEMA_VERSION
    status: Literal["running", "completed", "failed"]
    code_version: str
    started_at: str
    elapsed_seconds: float = Field(ge=0)
    source: SourceManifest | None
    model: str
    settings: dict[str, str | int | float | bool | None]
    counts: dict[str, int]
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    calls: list[Call]
    discarded: list[Discarded]
    failures: list[Failure]
