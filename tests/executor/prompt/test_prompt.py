from pathlib import Path

from executor.prompt import assemble_node_instruction

ROOT = Path(__file__).resolve().parents[3]

OBSERVE_NODE = {
    "category": "observe",
    "prompt": (
        "Inspect the document under review and determine, for each "
        "expected field, whether it is present and, if so, capture its "
        "value."
    ),
    "result_requirement": (
        "A summary listing each expected field, whether it was present, "
        "and the captured value."
    ),
}

PROCESS_NODE = {
    "category": "process",
    "prompt": (
        "Recalculate the expected total from the document and compare it "
        "to the reported total."
    ),
    "result_requirement": (
        "A summary reporting the computed total, the reported total, and "
        "whether the check is valid or invalid."
    ),
    "next": ["next_check"],
}


def instruction(
    node: dict,
    node_id: str,
    *,
    attempt: int = 1,
    graph_guidance: str = "",
    node_guidance: str = "",
) -> str:
    return assemble_node_instruction(
        node_id=node_id,
        attempt=attempt,
        node=node,
        graph_guidance=graph_guidance,
        node_guidance=node_guidance,
    )


def test_observe_instruction_snapshot() -> None:
    assert instruction(OBSERVE_NODE, "capture_expected_fields") == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: capture_expected_fields\n"
        "Category: observe\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Inspect the document under review and determine, for each "
        "expected field, whether it is present and, if so, capture its "
        "value.\n\n"
        "## Result requirement\n\n"
        "A summary listing each expected field, whether it was present, "
        "and the captured value.\n"
    )


def test_process_instruction_snapshot() -> None:
    assert instruction(
        PROCESS_NODE,
        "check_total",
        attempt=2,
    ) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: check_total\n"
        "Category: process\n"
        "Attempt: 2\n\n"
        "## Node instruction\n\n"
        "Recalculate the expected total from the document and compare it "
        "to the reported total.\n\n"
        "## Result requirement\n\n"
        "A summary reporting the computed total, the reported total, and "
        "whether the check is valid or invalid.\n"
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


def test_instruction_omits_empty_guidance_and_stable_runtime_rules() -> None:
    assembled = instruction(
        OBSERVE_NODE,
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


def test_instruction_preserves_graph_owned_text_and_hides_routes() -> None:
    node = PROCESS_NODE
    assembled = assemble_node_instruction(
        node_id="check_total",
        attempt=1,
        node=node,
        graph_guidance=None,
        node_guidance=None,
    )
    assert node["prompt"] in assembled
    assert node["result_requirement"] in assembled
    assert "next_check" not in assembled


def test_prompt_injects_output_schema() -> None:
    text = assemble_node_instruction(
        node_id="check_total",
        attempt=1,
        node=PROCESS_NODE,
        graph_guidance="",
        node_guidance="",
        output_schema={
            "type": "object",
            "properties": {"valid": {"type": "boolean"}},
        },
    )
    assert "## Required output schema" in text
    assert "structured_result" in text


def test_prompt_omits_output_schema_when_absent() -> None:
    text = assemble_node_instruction(
        node_id="check_total",
        attempt=1,
        node=PROCESS_NODE,
        graph_guidance="",
        node_guidance="",
    )
    assert "Required output schema" not in text


def test_executor_prompt_contains_stable_contract() -> None:
    text = (
        ROOT / "src" / "executor" / "prompt" / "executor.md"
    ).read_text(encoding="utf-8")
    required = [
        "Treat the supplied node prompt, result requirement, category, and allowed outcomes as authoritative",
        "Apply supplied graph-wide and node-specific human guidance additively",
        "Use a todo or planning tool only for multiple distinct sub-findings",
        "Do not invent missing evidence",
        'reason_codes: ["missing_input"]',
        "Match variables by meaning and scope",
        "Memory is injected context, not a filesystem path",
        "Use `list_request_documents` to discover available references",
        "Observe and Decide nodes must cite the inspected memory variable or document location",
        "For Decide nodes, return exactly one allowed outcome",
        "Never return a next-node ID",
    ]
    assert all(rule in text for rule in required)
