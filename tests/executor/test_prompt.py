from pathlib import Path

import pytest

from executor.graph import PolicyGraph
from executor.prompt import assemble_node_instruction

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub" / "package"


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
    assert instruction(graph, "capture_expected_fields", attempt=1) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: capture_expected_fields\n"
        "Category: observe\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Inspect the paystub for every expected field, accepting English or "
        "French labels. For each field, capture its content when present or an "
        "empty value when absent: Employer (Company) Name, including a name "
        "found in the logo; Current Regular Pay/Salary Amount, meaning the "
        "current standard regular pay or salary and possibly labeled Regular "
        "Time, not the rate; YTD Regular Pay/Salary Amount, possibly labeled "
        "Regular Time; Payment Date, possibly labeled Advice Date; YTD CPP/QPP "
        "and Current CPP/QPP, possibly labeled Government Pension; YTD EI; and "
        "Current EI. Write the captured Payment Date, YTD EI, and Current EI "
        "values to the predefined memory variables `payment_date`, "
        "`year_to_date_ei`, and `current_ei` for the applicable document. "
        "Record the presence check as invalid if any expected field is absent "
        "and valid only when all are present.\n\n"
        "## Result requirement\n\n"
        "Return a summary listing every expected field, its captured or empty "
        "value, and the overall valid or invalid finding. Confirm that "
        "`payment_date`, `year_to_date_ei`, and `current_ei` were populated in "
        "predefined memory for the applicable document. Include at least one "
        "evidence reference to the inspected paystub and enough evidence "
        "locators to support the captured fields. Do not return an outcome.\n"
    )


def test_process_instruction_snapshot(graph: PolicyGraph) -> None:
    assert instruction(graph, "check_current_base_pay", attempt=2) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: check_current_base_pay\n"
        "Category: process\n"
        "Attempt: 2\n\n"
        "## Node instruction\n\n"
        "Review the paystub evidence and recalculate current base pay. Normally"
        " calculate base pay as rate × hours. If hours or rate is missing, "
        "empty, non-numerical, or zero, leave the formula blank. If the rate "
        "already equals the reported current base pay, ignore hours and use the"
        " rate as base pay. Compare the recalculated value or required blank "
        "treatment with the reported current base pay and record the check as "
        "valid when it complies or invalid when it fails.\n\n"
        "## Result requirement\n\n"
        "Return a summary that states the rate, hours, reported current base "
        "pay, applied calculation or blank treatment, recalculated base pay "
        "when applicable, and the valid or invalid finding. Cite the paystub "
        "evidence used when available. Do not return an outcome.\n"
    )


def test_decide_instruction_snapshot_with_guidance() -> None:
    node = {
        "category": "decide",
        "prompt": "Decide whether the evidence supports the check.",
        "result_requirement": "Return valid or invalid with supporting evidence.",
        "branches": {
            "valid": {"description": "The check is supported.", "next": ["approved"]},
            "invalid": {"description": "The check fails.", "next": ["rejected"]},
        },
    }
    assert assemble_node_instruction(
        node_id="review_evidence",
        attempt=1,
        node=node,
        graph_guidance="Preserve uncertainty.",
        node_guidance="Use only applicable evidence.",
    ) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: review_evidence\n"
        "Category: decide\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Decide whether the evidence supports the check.\n\n"
        "## Human graph guidance\n\n"
        "Preserve uncertainty.\n\n"
        "## Human node guidance\n\n"
        "Use only applicable evidence.\n\n"
        "## Result requirement\n\n"
        "Return valid or invalid with supporting evidence.\n\n"
        "## Allowed outcomes\n\n"
        "- valid: The check is supported.\n"
        "- invalid: The check fails.\n"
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
        resources=["tables/ei_limits.csv"],
    )
    assert "## Available inputs" in assembled
    assert "files/paystub.png" in assembled
    assert "read_request_document" in assembled
    assert "not on the filesystem" in assembled
    assert "/resources/tables/ei_limits.csv" in assembled
    assert "read_file" in assembled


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
    node = graph.node("check_current_base_pay")
    assembled = assemble_node_instruction(
        node_id="check_current_base_pay",
        attempt=1,
        node=node,
        graph_guidance=None,
        node_guidance=None,
    )
    assert node["prompt"] in assembled
    assert node["result_requirement"] in assembled
    assert "check_current_gross_pay" not in assembled
