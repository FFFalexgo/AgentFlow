from pathlib import Path

import pytest

from executor.graph import PolicyGraph
from executor.prompt import assemble_node_instruction

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "dlmlfraud_124_paystub_test" / "package"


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
    assert instruction(graph, "capture_expected_fields") == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: capture_expected_fields\n"
        "Category: observe\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Inspect the paystub in the case input directory and determine, for "
        "each expected field below, whether it is present and, if so, "
        "capture its content/value. If a field is absent, record an empty "
        "value. Fields may appear in English or French.\n\n"
        "Expected fields:\n"
        "- Employer (Company) Name — often found in the logo.\n"
        "- Current Regular Pay/Salary Amount — the current amount for "
        'standard, regular pay or salary; may appear as "Regular Time"; '
        'this is NOT the "rate" amount.\n'
        "- YTD Regular Pay/Salary Amount — the YTD amount for standard, "
        'regular pay or salary; may appear as "Regular Time".\n'
        '- Payment Date — may appear as "Advice Date".\n'
        "- YTD CPP/QPP — may appear as Government Pension.\n"
        "- Current CPP/QPP — may appear as Government Pension.\n"
        "- YTD EI.\n"
        "- Current EI.\n\n"
        "Write the Payment Date to the `payment_date` runtime memory "
        "variable, keyed by the document identifier, because both "
        "annual-cap checks consume it. Leave the value blank when the field "
        "is absent.\n\n"
        "The finding is Invalid if any expected field required by the "
        "policy is missing. Cite the evidence (location on the paystub) "
        "for each captured field.\n\n"
        "## Result requirement\n\n"
        "A summary listing each expected field, whether it was present, and "
        "the captured value (or empty), with at least one evidence "
        "reference identifying where each captured value was found.\n"
    )


def test_process_instruction_snapshot(graph: PolicyGraph) -> None:
    assert instruction(
        graph,
        "base_pay_check",
        attempt=2,
    ) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: base_pay_check\n"
        "Category: process\n"
        "Attempt: 2\n\n"
        "## Node instruction\n\n"
        "Recalculate the current base pay from the paystub in the case "
        "input directory and compare it to the reported current base "
        "pay.\n\n"
        "Steps:\n"
        "1. Read the current rate and current hours from the paystub.\n"
        "2. Compute expected base pay as rate × hours.\n"
        "3. If either hours or rate is missing, empty, non-numerical, or "
        "zero, leave the computed base pay blank (do not compute).\n"
        "4. Special case: if the rate value already equals the reported "
        "current base pay, ignore hours and treat the rate as the base "
        "pay.\n"
        "5. Compare the computed base pay to the reported current base "
        "pay.\n\n"
        "The check is valid when the computed base pay matches the "
        "reported current base pay (or when the formula was correctly "
        "left blank per the rules). If it does not match, the finding is "
        "Invalid. Do not stop the overall workflow; record the finding and "
        "continue.\n\n"
        "## Result requirement\n\n"
        "A summary reporting the computed current base pay, the reported "
        "current base pay, and whether the check is valid or invalid.\n"
    )


def test_decide_instruction_snapshot_with_guidance() -> None:
    # The fixture graph has no decide-category node, so build one directly.
    node = {
        "category": "decide",
        "prompt": (
            "Compare EI values with the applicable CRA EI annual limit and "
            "include the pay date in the result. If Current EI is "
            "non-zero, skip the comparison and treat the check as valid. "
            "If both Current and YTD EI are zero or blank, skip the "
            "comparison and treat the check as invalid. If Current EI is "
            "zero or blank and YTD EI is non-zero, treat the check as "
            "valid only when YTD EI is less than or equal to the "
            "applicable EI cap; otherwise treat it as invalid. Require "
            "review if the approved cap data is unavailable."
        ),
        "result_requirement": (
            "Return exactly one semantic outcome: valid or invalid. Retain "
            "Current EI, YTD EI, pay date, applicable cap and source when "
            "used, the triggered rule, calculation evidence, and outcome. "
            "An invalid outcome is a Reject-level check failure."
        ),
        "branches": {
            "valid": {
                "description": (
                    "The EI rule is valid under the applicable "
                    "current/YTD condition and annual cap."
                )
            },
            "invalid": {
                "description": (
                    "The EI rule is invalid under the applicable "
                    "current/YTD condition or annual cap."
                )
            },
        },
    }
    assembled = assemble_node_instruction(
        node_id="ei_annual_limit_decision",
        attempt=1,
        node=node,
        graph_guidance="Preserve uncertainty.",
        node_guidance="Use only applicable evidence.",
    )
    assert assembled == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: ei_annual_limit_decision\n"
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
        "capture_expected_fields",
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


def test_available_inputs_section_lists_request_documents_and_resources() -> (
    None
):
    node = {
        "category": "observe",
        "prompt": "Read the document under review.",
        "result_requirement": "Report the captured values.",
    }
    assembled = assemble_node_instruction(
        node_id="extract_fields",
        attempt=1,
        node=node,
        graph_guidance=None,
        node_guidance=None,
        request_documents=["files/paystub.png"],
        resources=["files/tables/ei_limits.csv"],
    )
    assert "## Available inputs" in assembled
    assert "files/paystub.png" in assembled
    assert "files/tables/ei_limits.csv" in assembled
    assert "read_request_document" in assembled
    assert "not on the filesystem" in assembled


def test_available_inputs_section_omitted_when_no_inputs() -> None:
    node = {
        "category": "process",
        "prompt": "Recompute a value.",
        "result_requirement": "Report the result.",
    }
    assembled = assemble_node_instruction(
        node_id="recompute",
        attempt=1,
        node=node,
        graph_guidance=None,
        node_guidance=None,
    )
    assert "## Available inputs" not in assembled


def test_instruction_preserves_graph_owned_text_and_hides_routes(
    graph: PolicyGraph,
) -> None:
    node = graph.node("ei_annual_limit_check")
    assembled = assemble_node_instruction(
        node_id="ei_annual_limit_check",
        attempt=1,
        node=node,
        graph_guidance=None,
        node_guidance=None,
    )
    assert node["prompt"] in assembled
    assert node["result_requirement"] in assembled
    assert "cpp_qpp_annual_limit_check" not in assembled
