import copy
import json
import shutil
from pathlib import Path

import pytest

from executor.graph import PolicyGraph
from executor.validation import (
    OverlayValidationError,
    ValidationError,
    canonical_graph_hash,
    validate_overlay,
)

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub" / "package"
NODE_ID = "check_ei_annual_limit"


@pytest.fixture
def graph() -> dict:
    return json.loads(
        (POLICY_PACKAGE / "graph.json").read_text(encoding="utf-8")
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


def write_overlay(tmp_path: Path, overlay: dict) -> Path:
    path = tmp_path / "overlay.json"
    path.write_text(json.dumps(overlay), encoding="utf-8")
    return path


def test_example_overlay_is_valid_for_example_graph() -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    assert graph.hook_classes == {
        "pre_run": "hooks/paystub_ingest.py:PreRunHook"
    }


def test_overlay_loader_rejects_non_object_json(tmp_path: Path) -> None:
    package_root = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "policy-package",
    )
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
    package_root = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "policy-package",
    )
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
    package_root = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "policy-package",
    )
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
    package_root = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "policy-package",
    )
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


def test_overlay_rejects_invalid_output_schema(
    graph: dict,
    overlay: dict,
) -> None:
    overlay["nodes"][NODE_ID]["output_schema"] = {"type": "unknown"}
    with pytest.raises(OverlayValidationError) as raised:
        validate_overlay(overlay, graph)
    assert any(
        issue.code == "overlay_output_schema_invalid"
        and issue.path == f"$.nodes.{NODE_ID}.output_schema"
        for issue in raised.value.issues
    )


def test_policy_graph_returns_isolated_output_schema(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    overlay["nodes"][NODE_ID]["output_schema"] = {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "summary",
            "evidence_refs",
            "reason_codes",
            "state_updates",
        ],
        "properties": {
            "summary": {"type": "string"},
            "evidence_refs": {"type": "array"},
            "reason_codes": {"type": "array"},
            "state_updates": {"type": "object"},
        },
    }
    package_root = shutil.copytree(POLICY_PACKAGE, tmp_path / "package")
    write_overlay(package_root, overlay)
    policy_graph = PolicyGraph.load(package_root)
    first = policy_graph.output_schema(NODE_ID)
    assert first is not None
    first["type"] = "changed"
    assert policy_graph.output_schema(NODE_ID)["type"] == "object"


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
        "pre_run": "hooks/missing.py:PreRunHook"
    }
    package_root = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "policy-package",
    )
    write_overlay(package_root, overlay)
    with pytest.raises(ValueError, match="source does not exist"):
        PolicyGraph.load(package_root)


def test_policy_graph_rejects_hook_path_traversal(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    overlay["hooks"] = {
        "pre_run": "hooks/../runtime_hooks.py:PreRunHook"
    }
    package_root = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "policy-package",
    )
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
    package_root = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "policy-package",
    )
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
    package_root = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "policy-package",
    )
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
