"""Structured semantic results returned by node agents."""

from collections.abc import Mapping
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

SummaryText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=10_000,
    ),
]
OutcomeText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]
ReferenceText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=2_048,
    ),
]
ReasonCodeText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=128,
        pattern=r"^[a-z][a-z0-9_]*$",
    ),
]


class NodeResult(BaseModel):
    """Bounded semantic result returned by one node attempt."""

    model_config = ConfigDict(extra="forbid")

    summary: SummaryText
    outcome: OutcomeText | None = None
    evidence_refs: list[ReferenceText] = Field(
        default_factory=list,
        max_length=50,
    )
    reason_codes: list[ReasonCodeText] = Field(
        default_factory=list,
        max_length=50,
    )

    @model_validator(mode="after")
    def require_unique_lists(self) -> "NodeResult":
        """Reject duplicate evidence references and reason codes."""

        if len(self.evidence_refs) != len(set(self.evidence_refs)):
            raise ValueError("evidence_refs must be unique")
        if len(self.reason_codes) != len(set(self.reason_codes)):
            raise ValueError("reason_codes must be unique")
        return self


class NodeResultCategoryError(ValueError):
    """Raised when a result violates its graph node category."""


def validate_node_result(
    result: NodeResult,
    node: Mapping[str, Any],
) -> NodeResult:
    """Validate a bounded result against one validated graph node."""

    category = node.get("category")
    if category == "observe":
        if result.outcome is not None:
            raise NodeResultCategoryError(
                "Observe results must not include an outcome."
            )
        if not result.evidence_refs:
            raise NodeResultCategoryError(
                "Observe results require at least one evidence reference."
            )
    elif category == "process":
        if result.outcome is not None:
            raise NodeResultCategoryError(
                "Process results must not include an outcome."
            )
    elif category == "decide":
        if not result.evidence_refs:
            raise NodeResultCategoryError(
                "Decide results require at least one evidence reference."
            )
        allowed_outcomes = node.get("branches", {})
        if result.outcome not in allowed_outcomes:
            declared = ", ".join(allowed_outcomes) or "<none>"
            raise NodeResultCategoryError(
                f"Decide outcome must be one of: {declared}."
            )
    else:
        raise NodeResultCategoryError(f"Unsupported node category: {category!r}.")
    return result
