"""Information: definitions, examples and context, with the claims and calculations they state."""

import json
from typing import Annotated, Literal, Self

from pydantic import Field, StringConstraints, model_validator

from ..common.base import Contract, OriginalLines, ScopeId, Text
from .condition import ConditionTree
from .entity import Operand, Ref, TypedValue
from ..common.source import Evidence


InformationId = Annotated[str, StringConstraints(pattern=r"^I_L\d{4,}_\d{2,}$")]
ClaimId = Annotated[str, StringConstraints(pattern=r"^CL_L\d{4,}_\d{2,}$")]
CalculationId = Annotated[str, StringConstraints(pattern=r"^CA_L\d{4,}_\d{2,}$")]
# definition: needed to apply a rule; example: an instance; context: background not needed to apply any rule.
# A stated outcome ("when A happens, B will happen") is definition or context information, not a rule.
InformationKind = Literal["definition", "example", "context"]

EXPRESSION_ARITY = {
    "identity": (1, 1), "subtract": (2, 2), "divide": (2, 2),
    "add": (2, None), "multiply": (2, None), "min": (2, None), "max": (2, None), "sum": (1, None),
}


class Expression(Contract):
    """A calculation expression tree. It is data, never executed."""

    operator: Literal["identity", "add", "subtract", "multiply", "divide", "sum", "min", "max"]
    operands: list["Operand | Expression"] = Field(min_length=1)

    @model_validator(mode="after")
    def _arity(self) -> Self:
        low, high = EXPRESSION_ARITY[self.operator]
        if len(self.operands) < low or (high is not None and len(self.operands) > high):
            raise ValueError(f"{self.operator} takes {low}{'' if high == low else '+'} operands, got {len(self.operands)}")
        return self


Expression.model_rebuild()


def expression_refs(expression: "Expression | Operand") -> list[Operand]:
    """Every non-literal operand of an expression, in order."""
    if isinstance(expression, Expression):
        return [ref for operand in expression.operands for ref in expression_refs(operand)]
    return [] if isinstance(expression, TypedValue) else [expression]


class Claim(Contract):
    """One qualified statement the source makes: subject predicate object, under a condition, with evidence."""

    claim_id: ClaimId
    claim_type: Literal["definition", "rule", "assertion"] = "assertion"
    subject: Operand
    predicate: Text = Field(description="Normalized predicate; open vocabulary, grounded in the source.")
    source_predicate: Text | None = Field(default=None, description="The source wording when the predicate was normalized.")
    object: Operand | None = None
    condition: ConditionTree | None = None
    condition_status: Literal["unconditional", "conditional", "unresolved"] = Field(
        description="unconditional: the source states no condition; conditional: condition holds it; "
                    "unresolved: the source implies a condition it does not make clear (also raise an issue).",
    )
    period: Text | None = Field(default=None, description="A stated time qualification, in source words.")
    scope_id: ScopeId | None = None
    evidence: list[Evidence] = Field(min_length=1)

    @model_validator(mode="after")
    def _status(self) -> Self:
        if (self.condition_status == "conditional") != (self.condition is not None):
            raise ValueError("condition is required on, and only on, a conditional claim")
        return self


class Calculation(Contract):
    """How an attribute is computed. Expressions are data and are never executed."""

    calculation_id: CalculationId
    output: Ref
    inputs: list[Ref] = Field(default_factory=list)
    expression: Expression | None = None
    outcome: Literal["computed", "blank", "invalid"] = Field(
        default="computed", description="blank: the result is left empty; invalid: the calculation yields no usable value.",
    )
    condition: ConditionTree | None = None
    unit: Text | None = None
    rounding: Text | None = Field(default=None, description="The source's rounding convention, in source words.")
    period: Text | None = None
    scope_id: ScopeId | None = None
    evidence: list[Evidence] = Field(min_length=1)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if (self.outcome == "computed") != (self.expression is not None):
            raise ValueError("expression is required on, and only on, a computed calculation")
        if self.expression is not None:
            used = {json.dumps(r if isinstance(r, str) else r.model_dump(mode="json"), sort_keys=True) for r in expression_refs(self.expression)}
            listed = {json.dumps(r if isinstance(r, str) else r.model_dump(mode="json"), sort_keys=True) for r in self.inputs}
            if used != listed:
                raise ValueError("inputs must list exactly the entities and attributes the expression uses")
        return self


class Information(Contract):
    information_id: InformationId
    kind: InformationKind
    text: Text
    original_line: OriginalLines
    claims: list[Claim] = Field(default_factory=list)
    calculations: list[Calculation] = Field(default_factory=list)
