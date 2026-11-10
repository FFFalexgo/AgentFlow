"""Deterministic comparison tools shared across fixture policy graphs."""

from typing import Any

from pydantic import BaseModel, Field

from executor.tool.tool_utils import robust_tool


class ValuesMatchResult(BaseModel):
    """Outcome of comparing a computed amount to a reported amount."""

    matched: bool = Field(
        description="True when the two amounts are within `tolerance` of each other."
    )
    difference: float = Field(
        description="Absolute difference between the computed and reported amounts."
    )
    tolerance: float = Field(
        description="Maximum absolute difference the comparison allowed."
    )


@robust_tool("values_match", output_model=ValuesMatchResult, parse_docstring=True)
def values_match(
    computed: float,
    reported: float,
    tolerance: float = 1.00,
) -> dict[str, Any]:
    """Compare a computed amount to a reported amount.

    Use this to decide whether a computed value matches a reported value,
    without being tripped up by floating-point rounding noise from
    intermediate arithmetic.

    Args:
        computed: The amount this node calculated from the source inputs.
        reported: The amount to compare against. If the source does not
            print a single combined figure for this value, derive it from
            the relevant printed subtotals before calling this tool.
        tolerance: Maximum allowed absolute difference between `computed`
            and `reported` for them to still count as matching. Defaults to
            1.00 (one dollar).
    """

    difference = abs(computed - reported)
    return ValuesMatchResult(
        matched=difference <= tolerance,
        difference=difference,
        tolerance=tolerance,
    ).model_dump()
