"""Deterministic current-node instruction assembly."""

import json
from collections.abc import Mapping, Sequence
from typing import Any


def assemble_node_instruction(
    *,
    node_id: str,
    attempt: int,
    node: Mapping[str, Any],
    graph_guidance: str | None,
    node_guidance: str | None,
    request_documents: Sequence[str] = (),
    resources: Sequence[str] = (),
    output_schema: Mapping[str, Any] | None = None,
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
        f"## Node instruction\n\n{node['prompt']}",
    ]
    available = _available_inputs_section(request_documents, resources)
    if available:
        sections.append(available)
    if graph_guidance and graph_guidance.strip():
        sections.append(
            f"## Human graph guidance\n\n{graph_guidance}"
        )
    if node_guidance and node_guidance.strip():
        sections.append(
            f"## Human node guidance\n\n{node_guidance}"
        )
    sections.append(
        f"## Result requirement\n\n{node['result_requirement']}"
    )

    if output_schema:
        sections.append(
            "## Required output schema\n\n"
            "Return a `structured_result` matching this JSON Schema:\n\n"
            "```json\n"
            f"{json.dumps(output_schema, indent=2, ensure_ascii=False)}\n"
            "```"
        )

    if node["category"] == "decide":
        outcomes = [
            f"- {name}: {branch['description']}"
            for name, branch in node["branches"].items()
        ]
        sections.append("## Allowed outcomes\n\n" + "\n".join(outcomes))

    return "\n\n".join(sections) + "\n"


def _available_inputs_section(
    request_documents: Sequence[str],
    resources: Sequence[str],
) -> str | None:
    """Render the exact input names the node can read, or None when empty."""

    lines: list[str] = []
    if request_documents:
        lines.append(
            "Request documents (read only with `read_request_document`; "
            "they are not on the filesystem):"
        )
        lines.extend(f"- {path}" for path in request_documents)
    if resources:
        if lines:
            lines.append("")
        lines.append("Graph resources (read with `read_file`):")
        lines.extend(f"- /resources/{path}" for path in resources)
    if not lines:
        return None
    return "## Available inputs\n\n" + "\n".join(lines)
