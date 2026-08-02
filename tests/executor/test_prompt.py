from pathlib import Path

import pytest

from executor.graph import PolicyGraph
from executor.prompt import assemble_node_instruction

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub"


def instruction(
    graph: PolicyGraph,
    node_id: str,
    *,
    attempt: int = 1,
    graph_guidance: str = "",
    node_guidance: str = "",
) -> str:
    return assemble_node_instruction(
        node_id=node_id,
        attempt=attempt,
        node=graph.node(node_id),
        graph_guidance=graph_guidance,
        node_guidance=node_guidance,
    )


@pytest.fixture
def graph() -> PolicyGraph:
    return PolicyGraph.load(POLICY_PACKAGE)


def test_observe_instruction_snapshot(graph: PolicyGraph) -> None:
    assert instruction(graph, "check_3_1_expected_field_presence") == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: check_3_1_expected_field_presence\n"
        "Category: observe\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Check for each expected field in English or French and capture its "
        "value when present or an empty value when absent: Employer or "
        "Company Name, including a name found in a logo; Current Regular Pay "
        "or Salary Amount, including Regular Time but not a rate; YTD Regular "
        "Pay or Salary Amount, including Regular Time; Payment Date, "
        "including Advice Date; Current and YTD CPP or QPP, including "
        "Government Pension; and Current and YTD EI.\n\n"
        "## Result requirement\n\n"
        "Retain one auditable observation for every expected field with its "
        "matched label, captured or empty value, and source evidence. "
        "Identify all absent expected fields. Treat absence of an expected "
        "field as a Reject-level check failure.\n"
    )


def test_process_instruction_snapshot(graph: PolicyGraph) -> None:
    assert instruction(
        graph,
        "check_1_1_side_by_side_template",
        attempt=2,
    ) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: check_1_1_side_by_side_template\n"
        "Category: process\n"
        "Attempt: 2\n\n"
        "## Node instruction\n\n"
        "Present the submitted document and matched template next to each "
        "other. Make corresponding fields directly comparable without "
        "requiring the reviewer to sweep across or toggle between separate "
        "views.\n\n"
        "## Result requirement\n\n"
        "Retain the side-by-side comparison artifact and whether both "
        "documents and their corresponding fields are directly comparable. "
        "Treat failure to meet the presentation requirements as a "
        "Reject-level check failure.\n"
    )


def test_decide_instruction_snapshot_with_guidance(
    graph: PolicyGraph,
) -> None:
    assert instruction(
        graph,
        "check_4_11_ei_annual_limit",
        graph_guidance="Preserve uncertainty.",
        node_guidance="Use only applicable evidence.",
    ) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: check_4_11_ei_annual_limit\n"
        "Category: decide\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Compare EI values with the applicable CRA EI annual limit and "
        "include the pay date in the result. If Current EI is non-zero, skip "
        "the comparison and treat the check as valid. If both Current and "
        "YTD EI are zero or blank, skip the comparison and treat the check "
        "as invalid. If Current EI is zero or blank and YTD EI is non-zero, "
        "treat the check as valid only when YTD EI is less than or equal to "
        "the applicable EI cap; otherwise treat it as invalid. Require "
        "review if the approved cap data is unavailable.\n\n"
        "## Human graph guidance\n\n"
        "Preserve uncertainty.\n\n"
        "## Human node guidance\n\n"
        "Use only applicable evidence.\n\n"
        "## Result requirement\n\n"
        "Return exactly one semantic outcome: valid or invalid. Retain "
        "Current EI, YTD EI, pay date, applicable cap and source when used, "
        "the triggered rule, calculation evidence, and outcome. An invalid "
        "outcome is a Reject-level check failure.\n\n"
        "## Allowed outcomes\n\n"
        "- valid: The EI rule is valid under the applicable current/YTD "
        "condition and annual cap.\n"
        "- invalid: The EI rule is invalid under the applicable current/YTD "
        "condition or annual cap.\n"
    )


def test_instruction_omits_empty_guidance_and_stable_runtime_rules(
    graph: PolicyGraph,
) -> None:
    assembled = instruction(
        graph,
        "check_3_1_expected_field_presence",
        graph_guidance="  ",
        node_guidance="",
    )
    excluded = [
        "Human graph guidance",
        "Human node guidance",
        "/memory.md",
        "/node-history.json",
        "max_attempts",
        "evidence_refs",
        "reason_codes",
        "next node",
    ]
    assert all(value not in assembled for value in excluded)


def test_instruction_preserves_graph_owned_text_and_hides_routes(
    graph: PolicyGraph,
) -> None:
    node = graph.node("check_4_11_ei_annual_limit")
    assembled = assemble_node_instruction(
        node_id="check_4_11_ei_annual_limit",
        attempt=1,
        node=node,
        graph_guidance=None,
        node_guidance=None,
    )
    assert node["prompt"] in assembled
    assert node["result_requirement"] in assembled
    assert "check_4_12_cpp_cpp2_qpp_annual_limit" not in assembled
