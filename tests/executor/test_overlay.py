import copy
import json
from pathlib import Path

import pytest

from executor.graph import PolicyGraph
from executor.validation import (
    OverlayValidationError,
    ValidationError,
    canonical_graph_hash,
    validate_overlay,
)
from tests.executor.runtime_helpers import (
    graph_document,
    node as synthetic_node,
    write_package,
)

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "dlmlfraud_124_paystub_test" / "package"
NODE_ID = "check_a"


@pytest.fixture
def graph() -> dict:
    return graph_document(
        entries=[NODE_ID],
        nodes={NODE_ID: synthetic_node("process")},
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
            NODE_ID: {
                "guidance": "Use only applicable evidence.",
                "knowledge_refs": [{"ref": "reference://additional@1"}],
                "skills": ["additional"],
            }
        },
    }


def write_synthetic_package(tmp_path: Path, graph: dict) -> Path:
    """Write a throwaway package on disk whose graph.json matches `graph`."""

    return write_package(
        tmp_path,
        entries=graph["entry_nodes"],
        nodes=graph["nodes"],
    )


def write_overlay(package_root: Path, overlay: dict) -> Path:
    path = package_root / "overlay.json"
    path.write_text(json.dumps(overlay), encoding="utf-8")
    return path


def test_example_overlay_is_valid_for_example_graph() -> None:
    # Smoke test of the checked-in example package, not generic overlay logic.
    graph = PolicyGraph.load(POLICY_PACKAGE)
    assert graph.node_hooks("ei_annual_limit_check")


def test_overlay_loader_rejects_non_object_json(
    tmp_path: Path,
    graph: dict,
) -> None:
    package_root = write_synthetic_package(tmp_path, graph)
    path = package_root / "overlay.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValidationError) as raised:
        PolicyGraph.load(package_root)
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
    package_root = write_synthetic_package(tmp_path, graph)
    write_overlay(package_root, overlay)
    with pytest.raises(OverlayValidationError) as raised:
        PolicyGraph.load(package_root)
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
    package_root = write_synthetic_package(tmp_path, graph)
    write_overlay(package_root, overlay)
    with pytest.raises(OverlayValidationError) as raised:
        PolicyGraph.load(package_root)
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
    package_root = write_synthetic_package(tmp_path, graph)
    write_overlay(package_root, overlay)
    with pytest.raises(OverlayValidationError) as raised:
        PolicyGraph.load(package_root)
    assert any(
        issue.code == "overlay_node_missing"
        and issue.path == "$.nodes.unknown_node"
        for issue in raised.value.issues
    )


def test_overlay_schema_failure_has_stable_issue(
    graph: dict,
    overlay: dict,
) -> None:
    overlay["nodes"][NODE_ID]["prompt"] = "Not additive."
    with pytest.raises(OverlayValidationError) as raised:
        validate_overlay(overlay, graph)
    assert any(
        issue.code == "schema_additionalProperties"
        and issue.path == f"$.nodes.{NODE_ID}"
        for issue in raised.value.issues
    )


def test_overlay_rejects_unknown_hook_phase(
    graph: dict,
    overlay: dict,
) -> None:
    overlay["hooks"] = {
        "before_node": "hooks/runtime_hooks.py:BeforeNodeHook"
    }
    with pytest.raises(OverlayValidationError) as raised:
        validate_overlay(overlay, graph)
    assert any(
        issue.code == "schema_additionalProperties"
        and issue.path == "$.hooks"
        for issue in raised.value.issues
    )


def test_policy_graph_rejects_missing_hook_source(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    overlay["hooks"] = {
        "pre_run": {
            "hook_class": "hooks/missing.py:PreRunHook",
            "max_attempts": 3,
        }
    }
    package_root = write_synthetic_package(tmp_path, graph)
    write_overlay(package_root, overlay)
    with pytest.raises(ValueError, match="source does not exist"):
        PolicyGraph.load(package_root)


def test_policy_graph_rejects_hook_path_traversal(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    overlay["hooks"] = {
        "pre_run": {
            "hook_class": "hooks/../runtime_hooks.py:PreRunHook",
            "max_attempts": 3,
        }
    }
    package_root = write_synthetic_package(tmp_path, graph)
    write_overlay(package_root, overlay)

    with pytest.raises(ValueError, match="unsafe source path"):
        PolicyGraph.load(package_root)


def test_reference_resolution_is_deterministic_and_non_mutating(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    new_ref = "reference://new@1"
    overlay["nodes"][NODE_ID]["knowledge_refs"] = [{"ref": new_ref}]
    overlay_before = copy.deepcopy(overlay)
    package_root = write_synthetic_package(tmp_path, graph)
    write_overlay(package_root, overlay)
    policy_graph = PolicyGraph.load(package_root)
    merged = policy_graph.knowledge_refs(NODE_ID)
    assert [item["ref"] for item in merged] == [new_ref]
    assert overlay == overlay_before
    merged[0]["ref"] = "changed"
    assert policy_graph.knowledge_refs(NODE_ID)[0]["ref"] == new_ref


def test_skill_names_merge_in_order_without_duplicates(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    graph["nodes"][NODE_ID]["skills"] = ["graph-skill", "shared"]
    overlay["nodes"][NODE_ID]["skills"] = ["shared", "overlay-skill"]
    overlay["overlay_metadata"]["target_graph"]["graph_hash"] = (
        canonical_graph_hash(graph)
    )
    package_root = write_synthetic_package(tmp_path, graph)
    (package_root / "graph.json").write_text(
        json.dumps(graph),
        encoding="utf-8",
    )
    write_overlay(package_root, overlay)

    policy_graph = PolicyGraph.load(package_root)

    assert policy_graph.skill_names(NODE_ID) == [
        "graph-skill",
        "shared",
        "overlay-skill",
    ]
