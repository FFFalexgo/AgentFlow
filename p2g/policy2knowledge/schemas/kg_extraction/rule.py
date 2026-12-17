"""Rules: the action, what it means (event) and the branch of a check it fills."""

from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ..common.base import Contract, OriginalLines, ScopeId, Text
from .condition import ConditionTree
from .entity import Operand, Role
from ..common.source import Evidence


# The `_inf` suffix marks an inferred "do nothing" rule for a branch the source leaves unstated.
INFERRED_SUFFIX = "_inf"
RuleId = Annotated[str, StringConstraints(pattern=r"^R_L\d{4,}_\d{2,}(_inf)?$")]
Actor = Literal["agent", "user", "system"]
Modality = Literal["must", "must_not", "should", "should_not", "may"]
# yes: the rule applies when its condition holds; no: when it fails.
Branch = Literal["yes", "no"]


class Action(Contract):
    actor: Actor
    modality: Modality
    do: Text


class Participant(Contract):
    role: Role
    target: Operand
    qualifiers: list[Text] = Field(default_factory=list, description='Material qualifiers such as "alone", "both", "corresponding".')
    evidence: Evidence | None = None


class Event(Contract):
    """What an action means. The action's actor, modality and `do` stay on the rule."""

    predicate: Text = Field(description="Normalized verb, e.g. use, validate, obtain.")
    source_text: Text | None = Field(default=None, description="The source wording of the predicate when it was normalized.")
    negated: bool = False
    temporal: Text | None = Field(default=None, description="A stated time qualification, in source words.")
    participants: list[Participant] = Field(min_length=1)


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
    event: Event | None = Field(default=None, description="What the action means; never on an inferred rule.")
    scope_id: ScopeId | None = None

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if is_inferred(self.rule_id) and (self.event is not None or self.scope_id is not None):
            raise ValueError(f"{self.rule_id} is inferred, so it holds no source-supported semantics")
        if error := rule_shape_error(self.rule_id, self.condition, self.branch, self.action):
            raise ValueError(error)
        return self
