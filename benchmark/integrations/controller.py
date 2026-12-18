"""Build fixed, public single-node AgentFlow controllers for native conversations."""

import argparse
import json
from pathlib import Path

from executor.graph import PolicyGraph


def generate_controllers(output: Path, scopes: tuple[str, ...], lookup: str) -> None:
    """Create the benchmark's public single-node packages in a fresh directory."""
    output.mkdir(parents=True, exist_ok=False)
    for scope in scopes:
        graph_id = f"episode_{scope}"
        title = f"Customer service for {scope.replace('_', ' ')}"
        prompt = (
            f"Handle the whole customer conversation for {scope.replace('_', ' ')}. "
            f"Consult {lookup} before acting or giving policy advice. Follow the applicable "
            "policy and use the available tools to verify facts and perform authorized actions. "
            "Never invent a result. Make one tool call at a time. Use ask_customer for every "
            "customer-facing message, including the final answer. It waits for the next public "
            "reply. Stop calling tools and submit your internal summary once it reports that "
            "the conversation ended. Never send the summary to the customer."
        )
        graph = {
            "graph_metadata": {
                "graph_id": graph_id,
                "graph_version": "1.0.0",
                "schema_version": "2.0.0",
                "policy_id": graph_id,
                "generated_at": "2026-12-18T00:00:00Z",
                "lifecycle_status": "generated",
                "generator": {"model": "manual", "reasoning_effort": "manual"},
            },
            "policy_sources": {
                "protocol": {"title": title, "version": "1", "uri": "policy.md"}
            },
            "segments": [{"segment_id": "dialogue", "title": title, "node_ids": ["serve"]}],
            "entry_nodes": ["serve"],
            "nodes": {"serve": {
                "title": title,
                "category": "process",
                "prompt": prompt,
                "result_requirement": "Summarize verified actions after the customer session ends.",
                "policy_refs": [{"source_id": "protocol", "segment_id": "dialogue"}],
                "knowledge_refs": [],
                "skills": [],
                "control": {
                    "control_action": {
                        "on_broken_workspace": "fail", "on_missing_input": "fail",
                        "on_invalid_output": "fail", "on_error": "fail",
                    },
                    "max_attempts": 1,
                },
                "next": [],
            }},
        }
        memory = {
            "metadata": {
                "format_version": "1.0.0", "execution_id": "<execution_id>", "graph_id": graph_id,
            },
            "predefined_variables": {}, "working_variables": {}, "notes": "",
        }
        directory = output / scope / "package"
        directory.mkdir(parents=True)
        for filename, value in (("graph.json", graph), ("memory.json", memory)):
            (directory / filename).write_bytes(json.dumps(value, indent=2).encode())
        (directory / "policy.md").write_bytes(prompt.encode())
        PolicyGraph.load(directory)


def main(scopes: tuple[str, ...], lookup: str) -> None:
    """Write the selected benchmark's controller sources for export."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    generate_controllers(parser.parse_args().output, scopes, lookup)
