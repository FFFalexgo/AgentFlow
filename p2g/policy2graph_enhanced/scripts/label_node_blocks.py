"""Add validated block references to an already compiled policy graph."""

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


class NeedsReviewError(ValueError):
    """Raised when block references cannot be applied without guessing."""


def _load_json(path: Path, label: str) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise NeedsReviewError(f"Cannot read {label}: {error}") from error
    if not isinstance(value, dict):
        raise NeedsReviewError(f"{label} must be a JSON object.")
    return value


def _validate_registry(registry: dict[str, Any]) -> dict[str, dict[str, Any]]:
    policy = registry.get("policy")
    blocks = registry.get("blocks")
    if not isinstance(policy, dict) or not isinstance(blocks, list) or not blocks:
        raise NeedsReviewError("Block registry must contain policy metadata and blocks.")
    indexed: dict[str, dict[str, Any]] = {}
    for expected_order, block in enumerate(blocks, start=1):
        if not isinstance(block, dict):
            raise NeedsReviewError("Block registry contains a non-object block.")
        block_id = block.get("block_id")
        if not isinstance(block_id, str) or not block_id or block_id in indexed:
            raise NeedsReviewError("Block registry contains missing or duplicate block IDs.")
        if block.get("order") != expected_order:
            raise NeedsReviewError("Block registry blocks must be in contiguous source order.")
        indexed[block_id] = block
    return indexed


def _validate_policy_identity(graph: dict[str, Any], registry: dict[str, Any]) -> None:
    metadata = graph.get("graph_metadata")
    policy = registry.get("policy")
    if not isinstance(metadata, dict) or not isinstance(policy, dict):
        raise NeedsReviewError("Graph or registry policy metadata is missing.")
    if metadata.get("policy_id") != policy.get("policy_id"):
        raise NeedsReviewError("Registry policy_id does not match graph_metadata.policy_id.")

    sources = graph.get("policy_sources")
    if not isinstance(sources, dict):
        raise NeedsReviewError("Graph policy_sources is missing.")
    source_uri = policy.get("source_uri")
    version = policy.get("version")
    if not any(
        isinstance(source, dict)
        and source.get("uri") == source_uri
        and source.get("version") == version
        for source in sources.values()
    ):
        raise NeedsReviewError(
            "Registry source_uri and version do not match a graph policy source."
        )


def _mapping_refs(decisions: dict[str, Any], node_id: str) -> list[dict[str, Any]]:
    nodes = decisions.get("nodes")
    if not isinstance(nodes, dict) or node_id not in nodes:
        raise NeedsReviewError(f"Node '{node_id}' has no reference decision.")
    node = nodes[node_id]
    if not isinstance(node, dict) or not isinstance(node.get("policy_refs"), list):
        raise NeedsReviewError(f"Node '{node_id}' needs a policy_refs decision list.")
    return node["policy_refs"]


def _apply_refs(
    graph: dict[str, Any], decisions: dict[str, Any], blocks: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    output = copy.deepcopy(graph)
    nodes = output.get("nodes")
    if not isinstance(nodes, dict) or not nodes:
        raise NeedsReviewError("Graph must contain nodes.")
    decision_nodes = decisions.get("nodes")
    if not isinstance(decision_nodes, dict) or set(decision_nodes) != set(nodes):
        raise NeedsReviewError("Reference decisions must cover exactly the graph nodes.")

    for node_id, node in nodes.items():
        if not isinstance(node, dict) or not isinstance(node.get("policy_refs"), list):
            raise NeedsReviewError(f"Node '{node_id}' has invalid policy_refs.")
        target_refs = node["policy_refs"]
        planned_refs = _mapping_refs(decisions, node_id)
        if len(target_refs) != len(planned_refs):
            raise NeedsReviewError(
                f"Node '{node_id}' must decide every existing policy_refs entry."
            )
        for index, (target, planned) in enumerate(zip(target_refs, planned_refs)):
            if not isinstance(target, dict) or not isinstance(planned, dict):
                raise NeedsReviewError(f"Node '{node_id}' has an invalid policy_refs decision.")
            if (
                target.get("source_id") != planned.get("source_id")
                or target.get("segment_id") != planned.get("segment_id")
            ):
                raise NeedsReviewError(
                    f"Node '{node_id}' decision {index + 1} does not match its policy_refs entry."
                )
            block_refs = planned.get("block_refs")
            if not isinstance(block_refs, list) or not block_refs or not all(
                isinstance(block_id, str) and block_id for block_id in block_refs
            ):
                raise NeedsReviewError(
                    f"Node '{node_id}' decision {index + 1} needs one or more block IDs."
                )
            if len(block_refs) != len(set(block_refs)):
                raise NeedsReviewError(
                    f"Node '{node_id}' decision {index + 1} contains duplicate block IDs."
                )
            if any(block_id not in blocks for block_id in block_refs):
                raise NeedsReviewError(
                    f"Node '{node_id}' decision {index + 1} references an unknown block ID."
                )
            orders = [int(blocks[block_id]["order"]) for block_id in block_refs]
            if orders != sorted(orders):
                raise NeedsReviewError(
                    f"Node '{node_id}' decision {index + 1} is not in registry source order."
                )
            if all(blocks[block_id].get("classification") == "info" for block_id in block_refs):
                raise NeedsReviewError(
                    f"Node '{node_id}' decision {index + 1} references only info blocks."
                )
            if "block_refs" in target and target["block_refs"] != block_refs:
                raise NeedsReviewError(
                    f"Node '{node_id}' decision {index + 1} conflicts with existing block refs."
                )
            target["block_refs"] = block_refs
    return output


def _validate_output_schema(graph: dict[str, Any], schema_path: Path) -> None:
    schema = _load_json(schema_path, "graph schema")
    errors = list(Draft202012Validator(schema).iter_errors(graph))
    if errors:
        raise NeedsReviewError(f"Labeled graph fails schema validation: {errors[0].message}")


def label_graph(
    graph_path: Path,
    registry_path: Path,
    decisions_path: Path,
    output_path: Path,
    schema_path: Path,
    force_policy_identity: bool = False,
) -> dict[str, Any]:
    """Apply a complete block-reference decision plan to a graph."""

    graph = _load_json(graph_path, "graph")
    registry = _load_json(registry_path, "block registry")
    decisions = _load_json(decisions_path, "reference decisions")
    if decisions.get("status", "ready") != "ready":
        raise NeedsReviewError("Reference decisions are marked needs_review.")
    blocks = _validate_registry(registry)
    if not force_policy_identity:
        _validate_policy_identity(graph, registry)
    output = _apply_refs(graph, decisions, blocks)
    _validate_output_schema(output, schema_path)
    if _remove_block_refs(graph) != _remove_block_refs(output):
        raise NeedsReviewError("Output would modify graph fields other than block_refs.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(output, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return output


def _remove_block_refs(graph: dict[str, Any]) -> dict[str, Any]:
    restored = copy.deepcopy(graph)
    for node in restored.get("nodes", {}).values():
        for policy_ref in node.get("policy_refs", []):
            policy_ref.pop("block_refs", None)
    return restored


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="label_node_blocks",
        description="Add reviewed policy block references to a compiled graph",
    )
    parser.add_argument("--graph", required=True, type=Path)
    parser.add_argument("--block-registry", required=True, type=Path)
    parser.add_argument("--decisions", required=True, type=Path)
    parser.add_argument("--output-root", required=True, type=Path)
    parser.add_argument(
        "--force-policy-identity",
        action="store_true",
        help="Apply reviewed references despite graph and registry policy metadata mismatch.",
    )
    parser.add_argument(
        "--schema",
        type=Path,
        default=Path(__file__).resolve().parents[3] / "schema" / "graph.schema.json",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        output_path = args.output_root / "graph.json"
        if args.graph.resolve() == output_path.resolve():
            raise NeedsReviewError("Output would overwrite the input graph.")
        label_graph(
            args.graph,
            args.block_registry,
            args.decisions,
            output_path,
            args.schema,
            args.force_policy_identity,
        )
    except NeedsReviewError as error:
        print(f"needs_review: {error}", file=sys.stderr)
        return 2
    print(f"wrote labeled graph to {args.output_root / 'graph.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())