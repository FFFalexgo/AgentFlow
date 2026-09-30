"""Graph-level tools for the dlmlfraud_124_paystub policy graph.

Graph-specific tools are defined here. Tools shared with other fixture
graphs are imported from `fixtures.shared_tools` and re-exported so
overlays only ever reference this module.
"""

from langchain_core.tools import tool

# shared tools
from fixtures.shared_tools.comparison_tools import values_match


# Specific tools
@tool("sum_line_items")
def sum_line_items(values: list[float]) -> float:
    """Add a list of paystub line-item amounts and return their exact sum.

    Use this instead of adding amounts by hand to avoid arithmetic mistakes
    when checking gross pay, deductions, or net pay totals.

    Args:
        values: The numeric amounts to add, e.g. one entry per earnings or
            deduction line read from the paystub. Pass an empty list if
            there are no items to add.

    Returns:
        The sum of every value in `values` (0.0 for an empty list).
    """

    return sum(values)


# Ensure include ALL tools needed from this file
__all__ = [
    "sum_line_items",
    "values_match"
]
