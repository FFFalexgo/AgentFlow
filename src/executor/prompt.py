"""Deterministic current-node instruction assembly."""

import json
from collections.abc import Mapping
from typing import Any


def assemble_node_instruction(
    *,
    node_id: str,
    attempt: int,
    node: Mapping[str, Any],
    graph_guidance: str | None,
    node_guidance: str | None,
    prompt_heading: str = "Node instruction",
    output_schema: Mapping[str, Any] | None = None,
    retry_error: str | None = None,
) -> str:
    """Assemble only the information that varies by node or attempt."""

    if attempt < 1:
        raise ValueError("attempt must be at least 1")

    sections = [
        "# Graph Node Execution",
        (
            "## Node identity\n\n"
            f"Node ID: {node_id}\n"
            f"Category: {node['category']}\n"
            f"Attempt: {attempt}"
        ),
        f"## {prompt_heading}\n\n{node['prompt']}",
    ]
    if graph_guidance and graph_guidance.strip():
        sections.append(
            f"## Human graph guidance\n\n{graph_guidance}"
        )
    if node_guidance and node_guidance.strip():
        sections.append(
            f"## Human node guidance\n\n{node_guidance}"
        )
    if retry_error and retry_error.strip():
        sections.append(
            "## Retry correction\n\n"
            "The previous attempt did not produce a valid NodeResult: "
            f"{retry_error}\n\n"
            "Regenerate the complete result. Return tool-call arguments as "
            "a JSON object and ensure the final NodeResult satisfies the "
            "required output schema."
        )
    sections.append(
        f"## Result requirement\n\n{node['result_requirement']}"
    )
    if output_schema is not None:
        sections.append(
            "## Required output schema\n\n"
            "Return a complete NodeResult JSON object that validates against "
            "this schema. This is an output contract, not an instruction to "
            "copy into the result.\n\n"
            "```json\n"
            f"{json.dumps(output_schema, ensure_ascii=False, indent=2)}\n"
            "```"
        )

    if node["category"] == "decide":
        outcomes = [
            f"- {name}: {branch['description']}"
            for name, branch in node["branches"].items()
        ]
        sections.append("## Allowed outcomes\n\n" + "\n".join(outcomes))

        terminal_outcomes = [
            name
            for name, branch in node["branches"].items()
            if not branch.get("next")
        ]
        if terminal_outcomes:
            sections.append(
                "## Terminal policy-path outcomes\n\n"
                "These outcomes end the current policy path: "
                + ", ".join(terminal_outcomes)
                + ". Before returning one of them, complete every customer "
                "communication and operational side effect required by the "
                "node policy using the available tools. Selecting an outcome "
                "or writing a summary does not execute those actions. Return "
                "the terminal outcome only after the required actions "
                "succeed."
            )
    elif not node.get("next"):
        sections.append(
            "## Terminal policy-path node\n\n"
            "This node ends the current policy path. Before completing it, "
            "perform every customer communication and operational side effect "
            "required by the node policy using the available tools. A summary "
            "alone does not execute those actions. Report completion only "
            "after the required actions succeed."
        )

    return "\n\n".join(sections) + "\n"
