"""Paystub fixture tools and their audited executor integration."""

from pathlib import Path

import pytest

from executor.graph import PolicyGraph
from executor.node_executor import load_node_tools
from executor.request import RunRequest
from executor.workspace import ExecutionWorkspace
from fixtures.dlmlfraud_124_paystub_test.package.tools.paystub_tools import (
    sum_line_items,
    values_match,
)

PACKAGE = (
    Path(__file__).resolve().parents[2]
    / "fixtures/dlmlfraud_124_paystub_test/package"
)
SUM_REFERENCE = "tools/paystub_tools.py:sum_line_items"
MATCH_REFERENCE = "tools/paystub_tools.py:values_match"


@pytest.mark.parametrize(
    ("values", "expected"),
    [([], 0.0), ([12.50], 12.50), ([10.25, 4.75, -2.0], 13.0)],
)
def test_sum_line_items(values: list[float], expected: float) -> None:
    assert sum_line_items.invoke({"values": values}) == pytest.approx(expected)


@pytest.mark.parametrize(
    ("computed", "reported", "expected"),
    [(100.0, 100.0, True), (100.0, 101.0, True), (101.0, 100.0, True),
     (100.0, 101.01, False), (101.01, 100.0, False)],
)
def test_values_match_default_tolerance(
    computed: float, reported: float, expected: bool,
) -> None:
    assert values_match.invoke({
        "computed": computed, "reported": reported,
    }) is expected


@pytest.mark.parametrize(
    ("computed", "reported", "tolerance", "expected"),
    [(100.0, 100.0, 0.0, True), (100.0, 100.5, 0.5, True),
     (100.0, 100.5, 0.25, False)],
)
def test_values_match_custom_tolerance(
    computed: float, reported: float, tolerance: float, expected: bool,
) -> None:
    assert values_match.invoke({
        "computed": computed, "reported": reported, "tolerance": tolerance,
    }) is expected


def test_paystub_overlay_loads_tools_from_workspace_audit(tmp_path: Path) -> None:
    graph = PolicyGraph.load(PACKAGE)
    assert graph.node_tools("current_gross_pay_check") == (SUM_REFERENCE,)
    assert graph.node_tools("current_total_deductions_check") == (
        SUM_REFERENCE, MATCH_REFERENCE,
    )
    assert graph.node_tools("ytd_gross_pay_check") == ()
    workspace = ExecutionWorkspace.initialize(
        graph=graph,
        request=RunRequest(
            text="Check the paystub totals.",
            documents=(),
            retain_documents=False,
        ),
        workspace_store_root=tmp_path / "runtime",
    )
    source = PACKAGE / "tools/paystub_tools.py"
    snapshot = workspace.audit_directory / "tools/paystub_tools.py"
    assert snapshot.read_bytes() == source.read_bytes()
    loaded = load_node_tools(
        workspace.audit_directory,
        graph.node_tools("current_total_deductions_check"),
    )
    assert [bound.name for bound in loaded] == ["sum_line_items", "values_match"]
    total = loaded[0].invoke({"values": [50.25, 49.75]})
    assert loaded[1].invoke({"computed": total, "reported": 100.50}) is True
    assert loaded[1].invoke({"computed": total, "reported": 102.0}) is False
