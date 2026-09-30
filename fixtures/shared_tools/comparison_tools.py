"""Deterministic comparison tools shared across fixture policy graphs."""

from langchain_core.tools import tool


@tool("values_match")
def values_match(computed: float, reported: float, tolerance: float = 1.00) -> bool:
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

    Returns:
        True if `computed` and `reported` are within `tolerance` of each
        other, False otherwise.
    """

    return abs(computed - reported) <= tolerance
