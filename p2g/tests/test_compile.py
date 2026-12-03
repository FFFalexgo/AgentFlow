"""Tests for the policy2graph compile command."""

import argparse
import copy
import importlib.util
import json
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
_MODULE_PATH = _HERE.parent / "policy2graph_enhanced" / "scripts" / "policy_graph.py"
_spec = importlib.util.spec_from_file_location("policy_graph", _MODULE_PATH)
assert _spec and _spec.loader
policy_graph = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(policy_graph)

_VALID_PLAN = _HERE / "fixtures" / "authoring_plan" / "valid.json"

# Executor loader for the load smoke test.
_validate_graph, _validate_overlay, _canonical_graph_hash = policy_graph._load_executor_validation()
from executor.graph import PolicyGraph  # noqa: E402  (import after src path is set)
from executor.middleware.memory import MemoryDocument  # noqa: E402


def _plan() -> dict[str, Any]:
    """Return a fresh copy of the valid authoring plan."""

    return copy.deepcopy(json.loads(_VALID_PLAN.read_text(encoding="utf-8")))


def _context(tmp_path: Path) -> dict[str, Any]:
    """Build a prepare context and source policy under tmp_path.

    Purpose: provide compile with output paths and a source policy.
    Inputs:
    - tmp_path (Path): pytest temporary directory.
    Outputs:
    - dict: a minimal prepare context.
    Typical response: {"paths": {"package_dir": ..., "artifacts_dir": ..., "policy_source": ...}}.
    """

    root = tmp_path / "out"
    policy = tmp_path / "policy.md"
    policy.write_text("# Sample Policy\n\nbody\n", encoding="utf-8")
    return {
        "paths": {
            "policy_source": str(policy),
            "output_root": str(root),
            "package_dir": str(root / "package"),
            "artifacts_dir": str(root / "artifacts"),
        }
    }


def _run_compile(tmp_path: Path, plan: dict[str, Any]) -> tuple[int, Path]:
    """Write context and plan, then run compile.

    Purpose: drive command_compile end to end.
    Inputs:
    - tmp_path (Path): temporary directory.
    - plan (dict): the authoring plan to compile.
    Outputs:
    - tuple[int, Path]: the exit code and the output root path.
    Typical response: (0, <tmp>/out).
    """

    context = _context(tmp_path)
    context_path = tmp_path / "prepare-context.json"
    plan_path = tmp_path / "authoring-plan.json"
    context_path.write_text(json.dumps(context), encoding="utf-8")
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    args = argparse.Namespace(context=str(context_path), plan=str(plan_path))
    code = policy_graph.command_compile(args)
    return code, Path(context["paths"]["output_root"])


def test_compile_produces_loadable_package(tmp_path: Path) -> None:
    """A valid plan compiles into a package that PolicyGraph.load accepts."""

    code, root = _run_compile(tmp_path, _plan())
    assert code == 0
    package = root / "package"
    for name in ("graph.json", "memory.json", "overlay.json", "policy.md"):
        assert (package / name).is_file(), name
    graph = json.loads((package / "graph.json").read_text(encoding="utf-8"))
    assert "node_id" not in graph["nodes"]["check_document"]
    assert graph["graph_metadata"]["lifecycle_status"] == "generated"
    memory = json.loads((package / "memory.json").read_text(encoding="utf-8"))
    assert memory["metadata"]["execution_id"] == "<execution_id>"
    assert memory["predefined_variables"]["eligibility_threshold"]["value"] == "50"
    assert memory["predefined_variables"]["eligibility_threshold"]["scope_kind"] == "Execution"
    assert memory["predefined_variables"]["eligibility_threshold"]["type"] == "str"
    # The compiled template must be one the executor can actually load.
    MemoryDocument.from_json((package / "memory.json").read_text(encoding="utf-8"))
    loaded = PolicyGraph.load(package)
    assert loaded.graph_id == "sample_policy"
    assert loaded.has_overlay


def test_compile_rejects_unknown_source_item(tmp_path: Path) -> None:
    """Integrity failure produces a report and writes no package."""

    plan = _plan()
    plan["target_nodes"][0]["source_item_ids"] = ["does_not_exist"]
    code, root = _run_compile(tmp_path, plan)
    assert code == 1
    assert not (root / "package").exists()
    report = json.loads((root / "artifacts" / "generation-report.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert any("does_not_exist" in message for message in report["errors"])


def test_compile_rejects_uncited_node_item(tmp_path: Path) -> None:
    """A node-disposition source item with no citing node is rejected."""

    plan = _plan()
    plan["source_items"].append(
        {"source_item_id": "item_orphan", "segment_id": "segment_1", "text": "Unused rule.", "disposition": "node"}
    )
    code, _ = _run_compile(tmp_path, plan)
    assert code == 1


def _extra_node(node_id: str, source_item_id: str, category: str, next_ids: list[str]) -> dict[str, Any]:
    """Build an extra Observe/Process node for topology tests.

    Purpose: assemble a schema-valid non-Decide node.
    Inputs:
    - node_id (str): the node id.
    - source_item_id (str): the source item it cites.
    - category (str): "observe" or "process".
    - next_ids (list[str]): the single-or-empty successor list.
    Outputs:
    - dict: an authoring target node.
    Typical response: a node dict with `next` set to next_ids.
    """

    return {
        "node_id": node_id,
        "segment_id": "segment_1",
        "source_item_ids": [source_item_id],
        "title": node_id.replace("_", " ").title(),
        "category": category,
        "prompt": f"Perform {node_id}.",
        "result_requirement": "A summary with at least one evidence reference.",
        "policy_refs": [{"source_id": "policy", "segment_id": "segment_1"}],
        "knowledge_refs": [],
        "skills": [],
        "control": {"control_action": {"on_broken_workspace": "needs_review", "on_missing_input": "needs_review", "on_invalid_output": "retry", "on_error": "needs_review"}, "max_attempts": 2},
        "next": next_ids,
    }


def test_compile_supports_process_node(tmp_path: Path) -> None:
    """A process node compiles into the graph in a single-predecessor chain."""

    plan = _plan()
    plan["source_items"].append({"source_item_id": "item_prep", "segment_id": "segment_1", "text": "Prepare the file.", "disposition": "node"})
    plan["target_nodes"].append(_extra_node("prepare_file", "item_prep", "process", ["decide_eligibility"]))
    next(n for n in plan["target_nodes"] if n["node_id"] == "check_document")["next"] = ["prepare_file"]
    code, root = _run_compile(tmp_path, plan)
    assert code == 0
    graph = json.loads((root / "package" / "graph.json").read_text(encoding="utf-8"))
    assert graph["nodes"]["prepare_file"]["category"] == "process"


def test_compile_supports_distinct_predecessor_fan_in(tmp_path: Path) -> None:
    """A single-entry graph may converge exclusive paths on an OR-merge."""

    plan = _plan()
    plan["source_items"].extend(
        [
            {"source_item_id": "item_pass", "segment_id": "segment_1", "text": "Prepare an approval.", "disposition": "node"},
            {"source_item_id": "item_reject", "segment_id": "segment_1", "text": "Prepare a rejection.", "disposition": "node"},
            {"source_item_id": "item_finish", "segment_id": "segment_1", "text": "Finalize the decision.", "disposition": "node"},
        ]
    )
    plan["target_nodes"].extend(
        [
            _extra_node("prepare_approval", "item_pass", "process", ["finalize"]),
            _extra_node("prepare_rejection", "item_reject", "process", ["finalize"]),
            _extra_node("finalize", "item_finish", "process", []),
        ]
    )
    decision = next(node for node in plan["target_nodes"] if node["node_id"] == "decide_eligibility")
    decision["branches"]["pass"]["next"] = ["prepare_approval"]
    decision["branches"]["reject"]["next"] = ["prepare_rejection"]
    code, root = _run_compile(tmp_path, plan)
    assert code == 0
    loaded = PolicyGraph.load(root / "package")
    assert loaded.node("prepare_approval")["next"] == ["finalize"]
    assert loaded.node("prepare_rejection")["next"] == ["finalize"]


def test_compile_supports_multiple_independent_entries(tmp_path: Path) -> None:
    """Independent entry paths compile and retain their declared order."""

    plan = _plan()
    plan["source_items"].append(
        {"source_item_id": "item_second", "segment_id": "segment_1", "text": "Perform an independent check.", "disposition": "node"}
    )
    plan["target_nodes"].append(
        _extra_node("second_check", "item_second", "process", [])
    )
    plan["entry_nodes"].append("second_check")

    code, root = _run_compile(tmp_path, plan)

    assert code == 0
    loaded = PolicyGraph.load(root / "package")
    assert loaded.entry_nodes == ("check_document", "second_check")

