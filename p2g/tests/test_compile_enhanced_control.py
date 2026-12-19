"""Tests for the policy2graph_enhanced compile command's default node control.

policy2graph_enhanced applies its default control profile (DEFAULT_CONTROL) in
code rather than requiring the authoring plan to restate it on every node; see
test_compile.py for the shared policy2graph compile behavior.
"""

import argparse
import copy
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

_HERE = Path(__file__).resolve().parent
_MODULE_PATH = _HERE.parent / "policy2graph_enhanced" / "scripts" / "policy_graph.py"
_spec = importlib.util.spec_from_file_location("policy_graph_enhanced", _MODULE_PATH)
assert _spec and _spec.loader
policy_graph = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(policy_graph)

pytestmark = pytest.mark.requires_executor

_VALID_PLAN = _HERE / "fixtures" / "authoring_plan" / "valid.json"


def _plan() -> dict[str, Any]:
    """Return a fresh copy of the valid authoring plan."""

    return copy.deepcopy(json.loads(_VALID_PLAN.read_text(encoding="utf-8")))


def _context(tmp_path: Path) -> dict[str, Any]:
    """Build a prepare context and source policy under tmp_path."""

    root = tmp_path / "out"
    policy = tmp_path / "policy.md"
    policy.write_text("# Sample Policy\n\nbody\n", encoding="utf-8", newline="")
    return {
        "paths": {
            "policy_source": str(policy),
            "output_root": str(root),
            "package_dir": str(root / "package"),
            "artifacts_dir": str(root / "artifacts"),
        }
    }


def _run_compile(tmp_path: Path, plan: dict[str, Any]) -> tuple[int, Path]:
    """Write context and plan, then run compile."""

    context = _context(tmp_path)
    context_path = tmp_path / "prepare-context.json"
    plan_path = tmp_path / "authoring-plan.json"
    context_path.write_text(json.dumps(context), encoding="utf-8")
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    args = argparse.Namespace(context=str(context_path), plan=str(plan_path))
    code = policy_graph.command_compile(args)
    return code, Path(context["paths"]["output_root"])


def test_compile_applies_default_control_when_omitted(tmp_path: Path) -> None:
    """A node without `control` in the plan gets DEFAULT_CONTROL in the graph."""

    plan = _plan()
    del plan["target_nodes"][0]["control"]
    code, root = _run_compile(tmp_path, plan)
    assert code == 0
    graph = json.loads((root / "package" / "graph.json").read_text(encoding="utf-8"))
    assert graph["nodes"]["check_document"]["control"] == policy_graph.DEFAULT_CONTROL


def test_compile_honors_explicit_control_override(tmp_path: Path) -> None:
    """A node's own `control` in the plan is kept instead of the default."""

    plan = _plan()
    assert plan["target_nodes"][0]["control"] != policy_graph.DEFAULT_CONTROL
    code, root = _run_compile(tmp_path, plan)
    assert code == 0
    graph = json.loads((root / "package" / "graph.json").read_text(encoding="utf-8"))
    assert graph["nodes"]["check_document"]["control"] == plan["target_nodes"][0]["control"]


_REGISTER_PATH = _HERE.parent / "policy2graph_enhanced" / "scripts" / "register_blocks.py"
_register_spec = importlib.util.spec_from_file_location("register_blocks", _REGISTER_PATH)
assert _register_spec and _register_spec.loader
register_blocks = importlib.util.module_from_spec(_register_spec)
_register_spec.loader.exec_module(register_blocks)


def _with_block_refs(plan: dict[str, Any], block_refs: list[str]) -> dict[str, Any]:
    """Attach the same block_refs to every node policy reference."""

    for node in plan["target_nodes"]:
        for ref in node["policy_refs"]:
            ref["block_refs"] = list(block_refs)
    return plan


def _write_registry(tmp_path: Path, policy_bytes: bytes | None = None) -> Path:
    """Register the test policy (one info block, one task block) as block-registry.json."""

    source = policy_bytes if policy_bytes is not None else b"# Sample Policy\n\nbody\n"
    registration_plan = {
        "policy_id": "sample_policy",
        "version": "1.0",
        "source_uri": "policy.md",
        "blocks": [
            {"heading": "Sample Policy", "section_path": ["Sample Policy"], "start_line": 1, "end_line": 1, "classification": "info"},
            {"heading": "Body", "section_path": ["Sample Policy", "Body"], "start_line": 2, "end_line": 3},
        ],
    }
    registry = register_blocks.build_registry(tmp_path / "policy.md", source, registration_plan)
    path = tmp_path / "block-registry.json"
    path.write_text(json.dumps(registry), encoding="utf-8")
    return path


def _compile_with_registry(tmp_path: Path, plan: dict[str, Any], registry: Path | None) -> tuple[int, Path]:
    """Run compile with an optional --block-registry."""

    context = _context(tmp_path)
    context_path = tmp_path / "prepare-context.json"
    plan_path = tmp_path / "authoring-plan.json"
    context_path.write_text(json.dumps(context), encoding="utf-8")
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    args = argparse.Namespace(
        context=str(context_path), plan=str(plan_path), block_registry=str(registry) if registry else None
    )
    return policy_graph.command_compile(args), Path(context["paths"]["output_root"])


def test_compile_emits_registered_block_refs_with_consistent_overlay_hash(tmp_path: Path) -> None:
    """Validated block_refs land in graph.json before the overlay's graph hash is computed."""

    code, root = _compile_with_registry(tmp_path, _with_block_refs(_plan(), ["PB-0002"]), _write_registry(tmp_path))
    assert code == 0
    graph = json.loads((root / "package" / "graph.json").read_text(encoding="utf-8"))
    assert all(ref["block_refs"] == ["PB-0002"] for node in graph["nodes"].values() for ref in node["policy_refs"])
    overlay = json.loads((root / "package" / "overlay.json").read_text(encoding="utf-8"))
    _, validate_overlay, canonical_graph_hash = policy_graph._load_executor_validation()
    assert overlay["overlay_metadata"]["target_graph"]["graph_hash"] == canonical_graph_hash(graph)
    validate_overlay(overlay, graph)
    report = json.loads((root / "artifacts" / "generation-report.json").read_text(encoding="utf-8"))
    assert report["block_registry"]["unreferenced_task_blocks"] == []


@pytest.mark.parametrize(
    ("block_refs", "policy_bytes", "message"),
    [
        (None, None, "needs one or more block IDs"),
        (["PB-0001"], None, "only info blocks"),
        (["PB-0009"], None, "unknown block ID"),
        (["PB-0002"], b"# Other Policy\n\nbody\n", "content_hash mismatch"),
    ],
)
def test_compile_rejects_invalid_block_refs(
    tmp_path: Path, block_refs: list[str] | None, policy_bytes: bytes | None, message: str
) -> None:
    """Missing, info-only, unknown, or wrong-policy block references fail compile."""

    plan = _plan() if block_refs is None else _with_block_refs(_plan(), block_refs)
    code, root = _compile_with_registry(tmp_path, plan, _write_registry(tmp_path, policy_bytes))
    assert code == 1
    assert not (root / "package" / "graph.json").exists()
    report = json.loads((root / "artifacts" / "generation-report.json").read_text(encoding="utf-8"))
    assert any(message in error for error in report["errors"])


def test_compile_rejects_block_refs_without_registry(tmp_path: Path) -> None:
    """block_refs cannot be emitted unvalidated when no registry is supplied."""

    code, root = _compile_with_registry(tmp_path, _with_block_refs(_plan(), ["PB-0002"]), None)
    assert code == 1
    report = json.loads((root / "artifacts" / "generation-report.json").read_text(encoding="utf-8"))
    assert any("--block-registry" in error for error in report["errors"])
