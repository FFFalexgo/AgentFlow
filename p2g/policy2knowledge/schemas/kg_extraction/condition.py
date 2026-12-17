"""Atomic checks and the condition tree that combines them."""

import json
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ..common.base import Contract, ScopeId, Text
from .entity import Ref, TypedValue
from ..common.source import Evidence


ConditionId = Annotated[str, StringConstraints(pattern=r"^C_\d{4,}_\d{2,}$")]
Operator = Literal[
    "equal", "not_equal",
    "greater_than", "greater_than_or_equal", "less_than", "less_than_or_equal",
    "one_of", "not_one_of",
    "exists", "not_exists",
]
Value = str | int | float | bool | list[str] | None
ORDERING = ("greater_than", "greater_than_or_equal", "less_than", "less_than_or_equal")


class Condition(Contract):
    """One atomic check: `subject operator value`.

    The text fields keep the source wording and drive execution. The optional typed fields say which
    entities and attributes the wording is about; the same wording about another entity is another check.
    """

    condition_id: ConditionId
    subject: Text
    operator: Operator
    value: Value
    subject_ref: Ref | None = Field(default=None, description="The entity or entity attribute checked.")
    typed_value: TypedValue | None = Field(default=None, description="The literal it is compared with.")
    value_ref: Ref | None = Field(default=None, description="An entity or attribute it is compared with instead of a literal.")
    quantifier: Literal["each", "any"] | None = Field(
        default=None, description="subject_ref names a variable: the check holds for each / any entity it ranges over.",
    )
    period: Text | None = Field(default=None, description="The compared period when the source states one.")
    scope_ids: list[ScopeId] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list, description="Where each use of this check is stated.")

    @model_validator(mode="after")
    def _typed_fits_operator(self) -> Self:
        typed, operator = self.typed_value, self.operator
        if (typed is not None or self.value_ref is not None or self.quantifier is not None) and self.subject_ref is None:
            raise ValueError("typed_value, value_ref and quantifier need subject_ref")
        if typed is not None and self.value_ref is not None:
            raise ValueError("a check compares with typed_value or value_ref, not both")
        if operator in ("exists", "not_exists") and (typed is not None or self.value_ref is not None):
            raise ValueError(f"{operator} compares with nothing")
        if operator in ORDERING and typed is not None and typed.kind not in ("quantity", "number", "date"):
            raise ValueError(f"{operator} compares a quantity, number or date, not a {typed.kind}")
        if operator in ("one_of", "not_one_of"):
            if self.value_ref is not None or (typed is not None and (typed.kind != "enumeration" or typed.values is None)):
                raise ValueError(f"{operator} compares with an enumeration of values")
        elif typed is not None and typed.values is not None:
            raise ValueError(f"{operator} compares with one value")
        return self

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

    def key(self) -> tuple[str, str, str, str]:
        """Identity used to merge duplicate registrations.

        Typed bindings take part: the same wording about another entity is a different check.
        Evidence and scope are occurrences of a check, not part of its identity.
        """
        value = self.value.casefold() if isinstance(self.value, str) else repr(self.value)
        binding = {
            name: getattr(self, name).model_dump(mode="json") if hasattr(getattr(self, name), "model_dump") else getattr(self, name)
            for name in ("subject_ref", "typed_value", "value_ref", "quantifier", "period")
            if getattr(self, name) is not None
        }
        return self.subject.strip().casefold(), self.operator, value, json.dumps(binding, sort_keys=True)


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
