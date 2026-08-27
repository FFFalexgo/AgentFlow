import json
from pathlib import Path
from typing import Any

from executor.prompt import assemble_node_instruction

OBSERVE_NODE = {
    "category": "observe",
    "prompt": "Inspect the supplied evidence.",
    "result_requirement": "Return a supported observation.",
    "next": ["hidden_route"],
}
PROCESS_NODE = {
    "category": "process",
    "prompt": "Prepare the comparison.",
    "result_requirement": "Return a concise summary.",
    "next": ["hidden_route"],
}
DECIDE_NODE = {
    "category": "decide",
    "prompt": "Decide whether the evidence is valid.",
    "result_requirement": "Return one declared outcome.",
    "branches": {
        "valid": {
            "description": "The evidence is valid.",
            "next": ["hidden_route"],
        },
        "invalid": {
            "description": "The evidence is invalid.",
            "next": ["hidden_route"],
        },
    },
}


def instruction(
    node_id: str,
    node: dict[str, Any],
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
    assert instruction("observe", OBSERVE_NODE) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: observe\n"
        "Category: observe\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Inspect the supplied evidence.\n\n"
        "## Result requirement\n\n"
        "Return a supported observation.\n"
    )


def test_process_instruction_snapshot() -> None:
    assert instruction("process", PROCESS_NODE, attempt=2) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: process\n"
        "Category: process\n"
        "Attempt: 2\n\n"
        "## Node instruction\n\n"
        "Prepare the comparison.\n\n"
        "## Result requirement\n\n"
        "Return a concise summary.\n"
    )


def test_decide_instruction_snapshot_with_guidance() -> None:
    assert instruction(
        "decide",
        DECIDE_NODE,
        graph_guidance="Preserve uncertainty.",
        node_guidance="Use only applicable evidence.",
    ) == (
        "# Graph Node Execution\n\n"
        "## Node identity\n\n"
        "Node ID: decide\n"
        "Category: decide\n"
        "Attempt: 1\n\n"
        "## Node instruction\n\n"
        "Decide whether the evidence is valid.\n\n"
        "## Human graph guidance\n\n"
        "Preserve uncertainty.\n\n"
        "## Human node guidance\n\n"
        "Use only applicable evidence.\n\n"
        "## Result requirement\n\n"
        "Return one declared outcome.\n\n"
        "## Allowed outcomes\n\n"
        "- valid: The evidence is valid.\n"
        "- invalid: The evidence is invalid.\n"
    )


def test_instruction_omits_empty_guidance_and_runtime_details() -> None:
    assembled = instruction(
        "observe",
        OBSERVE_NODE,
        graph_guidance="  ",
    )
    excluded = [
        "Human graph guidance",
        "Human node guidance",
        "runtime-state.json",
        "/node-history.json",
        "max_attempts",
        "evidence_refs",
        "reason_codes",
        "hidden_route",
    ]
    assert all(value not in assembled for value in excluded)


def test_instruction_preserves_graph_owned_text() -> None:
    assembled = instruction("process", PROCESS_NODE)
    assert PROCESS_NODE["prompt"] in assembled
    assert PROCESS_NODE["result_requirement"] in assembled


def test_instruction_supports_policy_text_heading() -> None:
    assembled = assemble_node_instruction(
        node_id="process",
        attempt=1,
        node=PROCESS_NODE,
        graph_guidance=None,
        node_guidance=None,
        prompt_heading="Policy text",
    )

    assert "## Policy text\n\nPrepare the comparison." in assembled
    assert "## Node instruction" not in assembled


def test_instruction_includes_required_output_schema() -> None:
    schema = {
        "type": "object",
        "properties": {"summary": {"type": "string"}},
    }
    assembled = assemble_node_instruction(
        node_id="process",
        attempt=1,
        node=PROCESS_NODE,
        graph_guidance="",
        node_guidance="",
        output_schema=schema,
    )
    assert "## Required output schema" in assembled
    assert '"summary": {' in assembled
    assert "validates against this schema" in assembled


def test_instruction_includes_previous_invalid_output_on_retry() -> None:
    assembled = assemble_node_instruction(
        node_id="process",
        attempt=2,
        node=PROCESS_NODE,
        graph_guidance=None,
        node_guidance=None,
        retry_error="Malformed NodeResult at column 27.",
    )

    assert "## Retry correction" in assembled
    assert "Malformed NodeResult at column 27." in assembled
    assert "arguments as a JSON object" in assembled


def test_retry_preserves_actionable_evidence_correction() -> None:
    error = (
        "Decide results require at least one evidence reference. "
        "Populate evidence_refs with runtime_state.<field> or a prior "
        "node_result.<node_id>."
    )
    assembled = assemble_node_instruction(
        node_id="decision",
        attempt=2,
        node=DECIDE_NODE,
        graph_guidance=None,
        node_guidance=None,
        retry_error=error,
    )

    assert error in assembled
    assert "Regenerate the complete result" in assembled


def test_decide_instruction_marks_only_process_ending_outcomes() -> None:
    node = {
        **DECIDE_NODE,
        "branches": {
            "continue": {
                "description": "Continue processing.",
                "next": ["next_node"],
            },
            "close": {
                "description": "Complete the required closure and end.",
                "next": [],
            },
        },
    }

    assembled = instruction("decide", node)

    assert "## Terminal policy-path outcomes" in assembled
    assert "These outcomes end the current policy path: close." in assembled
    assert (
        "Selecting an outcome or writing a summary does not execute" in assembled
    )


def test_terminal_process_instruction_requires_side_effects_before_completion(
) -> None:
    node = {**PROCESS_NODE, "next": []}

    assembled = instruction("process", node)

    assert "## Terminal policy-path node" in assembled
    assert "A summary alone does not execute those actions." in assembled


def test_cce0001_marks_every_leaf_route_as_terminal_policy_path() -> None:
    graph_path = (
        Path(__file__).resolve().parents[2]
        / "graph"
        / "cce0001"
        / "package"
        / "graph.json"
    )
    graph = json.loads(graph_path.read_text(encoding="utf-8"))
    terminal_routes = 0

    for node_id, node in graph["nodes"].items():
        assembled = instruction(node_id, node)
        if node["category"] == "decide":
            terminal_outcomes = [
                name
                for name, branch in node["branches"].items()
                if not branch["next"]
            ]
            terminal_routes += len(terminal_outcomes)
            if terminal_outcomes:
                assert "## Terminal policy-path outcomes" in assembled
                assert ", ".join(terminal_outcomes) in assembled
        elif not node["next"]:
            terminal_routes += 1
            assert "## Terminal policy-path node" in assembled

    assert terminal_routes == 36
