import copy
import json
from pathlib import Path

import pytest

from policy_graph_executor.graph import PolicyGraph
from policy_graph_executor.validation import (
    OverlayValidationError,
    ValidationError,
    canonical_graph_hash,
    validate_overlay,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def graph() -> dict:
    return json.loads(
        (ROOT / "schema" / "graph.example.json").read_text(encoding="utf-8")
    )


@pytest.fixture
def overlay(graph: dict) -> dict:
    return {
        "overlay_metadata": {
            "overlay_id": "reviewed_overlay",
            "version": "1.0.0",
            "target_graph": {
                "graph_id": graph["graph_metadata"]["graph_id"],
                "graph_hash": canonical_graph_hash(graph),
            },
        },
        "graph_guidance": "Preserve uncertainty.",
        "nodes": {
            "check_ei_cap": {
                "guidance": "Use only applicable evidence.",
                "knowledge_refs": [{"ref": "reference://additional@1"}],
                "skills": [{"ref": "skill://additional@1"}],
            }
        },
    }


def write_overlay(tmp_path: Path, overlay: dict) -> Path:
    path = tmp_path / "overlay.json"
    path.write_text(json.dumps(overlay), encoding="utf-8")
    return path


def test_example_overlay_is_valid_for_example_graph() -> None:
    graph = PolicyGraph.load(
        ROOT / "schema" / "graph.example.json",
        overlay_path=ROOT / "schema" / "overlay.example.json",
    )
    assert graph.node_guidance("check_ei_cap")


def test_overlay_loader_rejects_non_object_json(tmp_path: Path) -> None:
    path = tmp_path / "overlay.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValidationError) as raised:
        PolicyGraph.load(
            ROOT / "schema" / "graph.example.json",
            overlay_path=path,
        )
    assert (
        raised.value.issues[0].code == "schema_type"
        and raised.value.issues[0].path == "$"
    )


def test_overlay_graph_id_mismatch_has_stable_issue(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    overlay["overlay_metadata"]["target_graph"]["graph_id"] = "another_graph"
    with pytest.raises(OverlayValidationError) as raised:
        PolicyGraph.load(
            ROOT / "schema" / "graph.example.json",
            overlay_path=write_overlay(tmp_path, overlay),
        )
    assert (
        raised.value.issues[0].code == "overlay_graph_id_mismatch"
        and raised.value.issues[0].path
        == "$.overlay_metadata.target_graph.graph_id"
    )


def test_overlay_graph_hash_mismatch_has_stable_issue(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    overlay["overlay_metadata"]["target_graph"]["graph_hash"] = (
        "sha256:" + "0" * 64
    )
    with pytest.raises(OverlayValidationError) as raised:
        PolicyGraph.load(
            ROOT / "schema" / "graph.example.json",
            overlay_path=write_overlay(tmp_path, overlay),
        )
    assert (
        raised.value.issues[0].code == "overlay_graph_hash_mismatch"
        and raised.value.issues[0].path
        == "$.overlay_metadata.target_graph.graph_hash"
    )


def test_unknown_overlay_node_has_stable_issue(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    overlay["nodes"]["unknown_node"] = {}
    with pytest.raises(OverlayValidationError) as raised:
        PolicyGraph.load(
            ROOT / "schema" / "graph.example.json",
            overlay_path=write_overlay(tmp_path, overlay),
        )
    assert any(
        issue.code == "overlay_node_missing"
        and issue.path == "$.nodes.unknown_node"
        for issue in raised.value.issues
    )


def test_overlay_schema_failure_has_stable_issue(
    graph: dict,
    overlay: dict,
) -> None:
    overlay["nodes"]["check_ei_cap"]["prompt"] = "Not additive."
    with pytest.raises(OverlayValidationError) as raised:
        validate_overlay(overlay, graph)
    assert any(
        issue.code == "schema_additionalProperties"
        and issue.path == "$.nodes.check_ei_cap"
        for issue in raised.value.issues
    )


@pytest.mark.parametrize(
    ("field", "method_name", "new_ref"),
    [
        ("knowledge_refs", "knowledge_refs", "reference://new@1"),
        ("skills", "skill_bindings", "skill://new@1"),
    ],
)
def test_reference_resolution_is_deterministic_and_non_mutating(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
    field: str,
    method_name: str,
    new_ref: str,
) -> None:
    graph_references = graph["nodes"]["check_ei_cap"][field]
    overlay["nodes"]["check_ei_cap"][field] = [
        copy.deepcopy(graph_references[0]),
        {"ref": new_ref},
    ]
    overlay_before = copy.deepcopy(overlay)
    policy_graph = PolicyGraph.load(
        ROOT / "schema" / "graph.example.json",
        overlay_path=write_overlay(tmp_path, overlay),
    )
    merged = getattr(policy_graph, method_name)("check_ei_cap")
    assert [item["ref"] for item in merged] == [
        graph_references[0]["ref"],
        new_ref,
    ]
    assert overlay == overlay_before
    merged[0]["ref"] = "changed"
    assert getattr(policy_graph, method_name)("check_ei_cap")[0]["ref"] == (
        graph_references[0]["ref"]
    )
