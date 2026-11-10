"""Graph-level tools for the dlmlfraud_124_paystub policy graph.

Graph-specific tools are defined here. Tools shared with other fixture
graphs are imported from `fixtures.shared_tools` and re-exported so
overlays only ever reference this module.
"""

from typing import Any

from pydantic import BaseModel, Field

from executor.tool.tool_utils import robust_tool

# shared tools
from fixtures.shared_tools.comparison_tools import values_match


class SumLineItemsResult(BaseModel):
    """Exact sum of a list of paystub line-item amounts."""

    total: float = Field(
        description="Sum of every supplied amount; 0.0 when no amounts were given."
    )


# Specific tools
@robust_tool("sum_line_items", output_model=SumLineItemsResult, parse_docstring=True)
def sum_line_items(values: list[float]) -> dict[str, Any]:
    """Add a list of paystub line-item amounts and return their exact sum.

    Use this instead of adding amounts by hand to avoid arithmetic mistakes
    when checking gross pay, deductions, or net pay totals.

    Args:
        values: The numeric amounts to add, e.g. one entry per earnings or
            deduction line read from the paystub. Pass an empty list if
            there are no items to add.
    """

    return SumLineItemsResult(total=float(sum(values))).model_dump()


# Ensure include ALL tools needed from this file
__all__ = [
    "sum_line_items",
    "values_match",
]
