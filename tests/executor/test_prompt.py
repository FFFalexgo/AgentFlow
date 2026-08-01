from pathlib import Path

from executor.graph import PolicyGraph
from executor.prompt import assemble_node_instruction

ROOT = Path(__file__).resolve().parents[2]


def instruction(
    node_id: str,
    *,
    attempt: int = 1,
    graph_guidance: str = "",
    node_guidance: str = "",
) -> str:
    graph = PolicyGraph.load(ROOT / "schema" / "graph.example.json")
    return assemble_node_instruction(
        node_id=node_id,
        attempt=attempt,
        node=graph.node(node_id),
        graph_guidance=graph_guidance,
        node_guidance=node_guidance,
    )


def test_observe_instruction_snapshot() -> None:
    assert instruction("extract_fields") == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: extract_fields\n"
        "Category: observe\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Use the per-run memory to locate the current paystub. Extract the "
        "current-period and year-to-date EI deductions, preserve "
        "uncertainty, cite the exact document regions supporting the "
        "observation, and record durable findings in memory.\n\n"
        "## Result requirement\n\n"
        "Summarize which EI fields were found, identify missing or ambiguous "
        "fields, and cite the supporting document evidence.\n"
    )


def test_process_instruction_snapshot() -> None:
    assert instruction("prepare_review_note", attempt=2) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: prepare_review_note\n"
        "Category: process\n"
        "Attempt: 2\n\n"
        "## Node instruction\n\n"
        "Prepare a concise review note from the EI values and completed "
        "cap-check findings in the per-run memory. Preserve the selected "
        "outcome and the explanation needed by a reviewer, and save the "
        "durable note in memory.\n\n"
        "## Result requirement\n\n"
        "Summarize the note that was prepared and identify the decision "
        "history used as its basis.\n"
    )


def test_decide_instruction_snapshot_with_guidance() -> None:
    assert instruction(
        "check_ei_cap",
        graph_guidance="Preserve uncertainty.",
        node_guidance="Use only applicable evidence.",
    ) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: check_ei_cap\n"
        "Category: decide\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Use the durable findings in the per-run memory to compare the "
        "extracted year-to-date EI with the annual EI cap effective on the "
        "execution date. Account for uncertainty, select exactly one "
        "declared outcome, and explain the decisive evidence.\n\n"
        "## Human graph guidance\n\n"
        "Preserve uncertainty.\n\n"
        "## Human node guidance\n\n"
        "Use only applicable evidence.\n\n"
        "## Result requirement\n\n"
        "Return one declared outcome, a concise policy-grounded explanation, "
        "and the evidence supporting the decision.\n\n"
        "## Allowed outcomes\n\n"
        "- within_cap: The year-to-date EI deduction does not exceed the "
        "applicable annual cap.\n"
        "- over_cap: The year-to-date EI deduction exceeds the applicable "
        "annual cap.\n"
        "- insufficient_evidence: The available evidence is insufficient to "
        "determine whether the applicable annual cap was exceeded.\n"
    )


def test_instruction_omits_empty_guidance_and_stable_runtime_rules() -> None:
    assembled = instruction(
        "extract_fields",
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


def test_instruction_preserves_graph_owned_text_and_hides_routes() -> None:
    graph = PolicyGraph.load(ROOT / "schema" / "graph.example.json")
    node = graph.node("check_ei_cap")
    assembled = assemble_node_instruction(
        node_id="check_ei_cap",
        attempt=1,
        node=node,
        graph_guidance=None,
        node_guidance=None,
    )
    assert node["prompt"] in assembled
    assert node["result_requirement"] in assembled
    assert "prepare_review_note" not in assembled
