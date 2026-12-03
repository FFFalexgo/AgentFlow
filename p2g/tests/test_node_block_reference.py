"""Tests for deterministic node-to-block reference labeling."""

import copy
import importlib.util
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "p2g" / "policy2graph_enhanced" / "scripts" / "label_node_blocks.py"
SPEC = importlib.util.spec_from_file_location("label_node_blocks", MODULE_PATH)
assert SPEC and SPEC.loader
label_node_blocks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(label_node_blocks)


def _graph() -> dict:
    graph = json.loads((ROOT / "schema" / "graph.example.json").read_text(encoding="utf-8"))
    graph["graph_metadata"]["policy_id"] = "paystub"
    graph["policy_sources"]["paystub_policy"]["version"] = "0.1.0"
    graph["policy_sources"]["paystub_policy"]["uri"] = "policy/paystub.md"
    for node in graph["nodes"].values():
        for reference in node["policy_refs"]:
            reference.pop("block_refs", None)
    return graph


def _registry() -> dict:
    return {
        "policy": {"policy_id": "paystub", "version": "0.1.0", "source_uri": "policy/paystub.md"},
        "blocks": [
            {"block_id": "PB-0001", "order": 1, "classification": "info"},
            {"block_id": "PB-0002", "order": 2},
            {"block_id": "PB-0003", "order": 3},
        ],
    }


def _decisions() -> dict:
    return {
        "status": "ready",
        "nodes": {
            node_id: {
                "policy_refs": [
                    {"source_id": "paystub_policy", "segment_id": "ei_validation", "block_refs": ["PB-0002"]}
                ]
            }
            for node_id in _graph()["nodes"]
        },
    }


def _write_inputs(tmp_path: Path, decisions: dict | None = None) -> tuple[Path, Path, Path]:
    graph_path = tmp_path / "input.json"
    registry_path = tmp_path / "block-registry.json"
    decisions_path = tmp_path / "decisions.json"
    graph_path.write_text(json.dumps(_graph()), encoding="utf-8")
    registry_path.write_text(json.dumps(_registry()), encoding="utf-8")
    decisions_path.write_text(json.dumps(decisions or _decisions()), encoding="utf-8")
    return graph_path, registry_path, decisions_path


def test_label_graph_adds_only_ordered_block_refs_and_is_idempotent(tmp_path: Path) -> None:
    graph_path, registry_path, decisions_path = _write_inputs(tmp_path)
    schema_path = ROOT / "schema" / "graph.schema.json"
    output_path = tmp_path / "out" / "graph.json"

    labeled = label_node_blocks.label_graph(graph_path, registry_path, decisions_path, output_path, schema_path)
    original = json.loads(graph_path.read_text(encoding="utf-8"))
    assert label_node_blocks._remove_block_refs(labeled) == original
    assert labeled["nodes"]["extract_fields"]["policy_refs"][0]["block_refs"] == ["PB-0002"]

    repeated_path = tmp_path / "again" / "graph.json"
    repeated = label_node_blocks.label_graph(output_path, registry_path, decisions_path, repeated_path, schema_path)
    assert repeated == labeled


def test_label_graph_rejects_info_only_reference(tmp_path: Path) -> None:
    decisions = copy.deepcopy(_decisions())
    decisions["nodes"]["extract_fields"]["policy_refs"][0]["block_refs"] = ["PB-0001"]
    graph_path, registry_path, decisions_path = _write_inputs(tmp_path, decisions)

    with pytest.raises(label_node_blocks.NeedsReviewError, match="only info blocks"):
        label_node_blocks.label_graph(
            graph_path,
            registry_path,
            decisions_path,
            tmp_path / "out" / "graph.json",
            ROOT / "schema" / "graph.schema.json",
        )