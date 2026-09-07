"""Offline tests for the case-scoped tool wrapper."""

import pytest
from pydantic import BaseModel

from evaluator import EvaluatorTool, build_base_tool, build_base_tools


class Args(BaseModel):
    order_id: str


def test_build_base_tool_preserves_name_and_invokes_native():
    calls: list[str] = []

    def cancel_order(order_id: str) -> str:
        """Cancel one order."""
        calls.append(order_id)
        return f"cancelled {order_id}"

    tool = EvaluatorTool(
        name="cancel_order",
        description="Cancel one order.",
        func=cancel_order,
        args_schema=Args,
    )
    base = build_base_tool(tool)
    assert base.name == "cancel_order"
    assert base.description == "Cancel one order."
    assert base.invoke({"order_id": "A1"}) == "cancelled A1"
    assert calls == ["A1"]


def test_build_base_tools_rejects_duplicate_names():
    tool = EvaluatorTool(name="t", description="d", func=lambda: "x")
    with pytest.raises(ValueError, match="Duplicate"):
        build_base_tools([tool, tool])


def test_evaluator_tool_validates_inputs():
    with pytest.raises(ValueError):
        EvaluatorTool(name="", description="d", func=lambda: None)
    with pytest.raises(ValueError):
        EvaluatorTool(name="ok", description="d", func="not callable")  # type: ignore[arg-type]
