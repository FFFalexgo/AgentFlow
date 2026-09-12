"""Offline tests for the case-scoped tool wrapper."""

import pytest
from pydantic import BaseModel

from evaluator import EvaluatorTool, PreparedCase, build_base_tool, build_base_tools, index_tools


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


def test_evaluator_tool_validates_inputs():
    with pytest.raises(ValueError):
        EvaluatorTool(name="", description="d", func=lambda: None)
    with pytest.raises(ValueError):
        EvaluatorTool(name="ok", description="d", func="not callable")  # type: ignore[arg-type]


def test_index_preserves_bound_tools_and_rejects_ambiguous_names():
    first = EvaluatorTool(name="first", description="First.", func=lambda: "first")
    second = EvaluatorTool(name="second", description="Second.", func=lambda: "second")
    registry = index_tools(iter([second, first]))
    assert list(registry) == ["second", "first"]
    assert registry["first"] is first
    assert registry["second"] is second
    assert index_tools([]) == {}
    collision = EvaluatorTool(name="first", description="Other.", func=lambda: "other")
    with pytest.raises(ValueError, match="Duplicate"):
        index_tools([first, collision])
    with pytest.raises(TypeError, match="EvaluatorTool"):
        index_tools([first, "second"])


def test_prepared_tools_do_not_alias_the_supplied_collection_or_another_case():
    class Case(PreparedCase):
        def __init__(self):
            self.calls = 0
            supplied = [EvaluatorTool(name="change", description="Change this case.", func=self.change)]
            super().__init__(supplied)
            supplied.clear()

        def change(self) -> int:
            self.calls += 1
            return self.calls

        def evaluate(self, report):
            raise AssertionError("Only tool execution is exercised here.")

    first, second = Case(), Case()
    registry = index_tools(first.tools)
    assert registry["change"].func() == 1
    assert build_base_tools(first.tools)[0].invoke({}) == 2
    assert first.calls == 2 and second.calls == 0
    registry.clear()
    assert len(first.tools) == 1
    assert index_tools(second.tools)["change"].func() == 1
    with pytest.raises(ValueError, match="Duplicate"):
        PreparedCase.__init__(first, [*first.tools, *first.tools])
