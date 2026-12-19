import copy
import json
from pathlib import Path

import pytest

from executor.graph import PolicyGraph
from executor.validation import (
    GraphValidationError,
    OverlayValidationError,
    canonical_graph_hash,
    validate_graph,
    validate_overlay,
)
from tests.executor.runtime_helpers import (
    create_workspace,
    graph_document,
    node as synthetic_node,
    overlay_document,
    write_graph_package,
    write_overlay,
)

ROOT = Path(__file__).resolve().parents[2]
OVERLAY_NODE_ID = "check_a"
TOOLS_MODULE = '''
from langchain_core.tools import tool


@tool("double")
def double(value: float) -> float:
    """Double a number."""

    return value * 2
'''


@pytest.fixture
def graph() -> dict:
    return json.loads((ROOT / "schema" / "graph.example.json").read_text(encoding="utf-8"))


@pytest.fixture
def overlay_graph() -> dict:
    return graph_document(
        entries=[OVERLAY_NODE_ID],
        nodes={OVERLAY_NODE_ID: synthetic_node("process")},
    )


@pytest.fixture
def overlay(overlay_graph: dict) -> dict:
    return overlay_document(overlay_graph, OVERLAY_NODE_ID)


def issue_codes(error: GraphValidationError) -> set[str]:
    return {issue.code for issue in error.issues}


def add_to_first_segment(graph: dict, node_id: str) -> None:
    graph["segments"][0]["node_ids"].append(node_id)


def terminal_observe(graph: dict, title: str = "Independent entry") -> dict:
    node = copy.deepcopy(graph["nodes"]["extract_fields"])
    node["title"] = title
    node["next"] = []
    return node


def test_example_graph_is_valid(graph: dict) -> None:
    validate_graph(graph)


def test_canonical_hash_is_order_independent(graph: dict) -> None:
    reordered = dict(reversed(list(graph.items())))
    assert canonical_graph_hash(graph) == canonical_graph_hash(reordered)
    assert canonical_graph_hash(graph).startswith("sha256:")


def test_multiple_independent_entry_paths_are_valid(graph: dict) -> None:
    graph["nodes"]["second_entry"] = terminal_observe(graph)
    graph["entry_nodes"].append("second_entry")
    add_to_first_segment(graph, "second_entry")
    validate_graph(graph)


def test_schema_error_has_stable_code_and_path(graph: dict) -> None:
    del graph["nodes"]["extract_fields"]["prompt"]
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "schema_required" in issue_codes(raised.value)
    assert any(issue.path == "$.nodes.extract_fields" for issue in raised.value.issues)


def test_missing_entry_is_rejected(graph: dict) -> None:
    graph["entry_nodes"] = ["missing_node"]
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "entry_node_missing" in issue_codes(raised.value)


def test_missing_route_target_is_rejected(graph: dict) -> None:
    graph["nodes"]["extract_fields"]["next"] = ["missing_node"]
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "route_target_missing" in issue_codes(raised.value)


def test_fan_out_is_rejected(graph: dict) -> None:
    graph["nodes"]["extract_fields"]["next"] = ["check_ei_cap", "prepare_review_note"]
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "fan_out_unsupported" in issue_codes(raised.value)


def test_fan_in_from_distinct_predecessors_is_valid(graph: dict) -> None:
    graph["nodes"]["within_cap"] = terminal_observe(graph)
    graph["nodes"]["within_cap"]["next"] = ["prepare_review_note"]
    graph["nodes"]["check_ei_cap"]["branches"]["within_cap"]["next"] = ["within_cap"]
    add_to_first_segment(graph, "within_cap")
    validate_graph(graph)


def test_convergence_across_entry_paths_is_rejected(graph: dict) -> None:
    graph["nodes"]["second_entry"] = terminal_observe(graph)
    graph["nodes"]["second_entry"]["next"] = ["check_ei_cap"]
    graph["entry_nodes"].append("second_entry")
    add_to_first_segment(graph, "second_entry")
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "cross_entry_convergence_unsupported" in issue_codes(raised.value)


def test_same_predecessor_branches_do_not_create_fan_in(graph: dict) -> None:
    graph["nodes"]["check_ei_cap"]["branches"]["within_cap"]["next"] = ["prepare_review_note"]
    validate_graph(graph)


def test_cycle_is_rejected(graph: dict) -> None:
    graph["nodes"]["prepare_review_note"]["next"] = ["extract_fields"]
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "cycle_detected" in issue_codes(raised.value)


def test_unreachable_node_is_rejected(graph: dict) -> None:
    graph["nodes"]["unreachable"] = terminal_observe(graph)
    add_to_first_segment(graph, "unreachable")
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "unreachable_node" in issue_codes(raised.value)


def test_unknown_policy_source_is_rejected(graph: dict) -> None:
    graph["nodes"]["extract_fields"]["policy_refs"][0]["source_id"] = "missing_source"
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "policy_source_missing" in issue_codes(raised.value)


def test_segment_assignments_are_complete(graph: dict) -> None:
    graph["segments"][0]["node_ids"].remove("extract_fields")
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "segment_assignment_missing" in issue_codes(raised.value)


def test_segment_ids_are_unique(graph: dict) -> None:
    graph["segments"].append({"segment_id": graph["segments"][0]["segment_id"], "title": "Duplicate", "node_ids": []})
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert "segment_id_duplicate" in issue_codes(raised.value)


@pytest.mark.parametrize("node_id", ["extract_fields", "prepare_review_note"])
def test_observe_and_process_nodes_reject_decide_routing(
    graph: dict,
    node_id: str,
) -> None:
    node = graph["nodes"][node_id]
    node.pop("next")
    node["branches"] = {
        "complete": {"description": "Complete.", "next": []}
    }
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert any(
        issue.code == "schema_not" and issue.path == f"$.nodes.{node_id}"
        for issue in raised.value.issues
    )


def test_decide_node_rejects_linear_routing(graph: dict) -> None:
    node = graph["nodes"]["check_ei_cap"]
    node.pop("branches")
    node["next"] = []
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert any(
        issue.code == "schema_not"
        and issue.path == "$.nodes.check_ei_cap"
        for issue in raised.value.issues
    )


def test_invalid_max_attempts_has_a_stable_code_and_path(graph: dict) -> None:
    graph["nodes"]["extract_fields"]["control"]["max_attempts"] = 0
    with pytest.raises(GraphValidationError) as raised:
        validate_graph(graph)
    assert any(
        issue.code == "schema_minimum"
        and issue.path == "$.nodes.extract_fields.control.max_attempts"
        for issue in raised.value.issues
    )


# Each failure kind allows only the actions that are meaningful for it, because
# an authoring agent, not a script, chooses these values.
CONTROL_ACTIONS = {
    "on_broken_workspace": {"needs_review", "fail"},
    "on_missing_input": {"retry", "block", "needs_review", "fail"},
    "on_invalid_output": {"retry", "needs_review", "fail"},
    "on_error": {"retry", "needs_review", "fail"},
}


@pytest.mark.parametrize("field", sorted(CONTROL_ACTIONS))
def test_control_action_accepts_exactly_its_declared_actions(
    graph: dict,
    field: str,
) -> None:
    actions = graph["nodes"]["extract_fields"]["control"]["control_action"]
    allowed = CONTROL_ACTIONS[field]
    for value in allowed:
        actions[field] = value
        validate_graph(graph)
    for value in {"retry", "block", "needs_review", "fail"} - allowed:
        actions[field] = value
        with pytest.raises(GraphValidationError) as raised:
            validate_graph(graph)
        assert any(
            issue.code == "schema_enum"
            and issue.path
            == f"$.nodes.extract_fields.control.control_action.{field}"
            for issue in raised.value.issues
        )


def test_overlay_graph_id_mismatch_has_stable_issue(
    tmp_path: Path,
    overlay_graph: dict,
    overlay: dict,
) -> None:
    overlay["overlay_metadata"]["target_graph"]["graph_id"] = "another_graph"
    package_root = write_graph_package(tmp_path, overlay_graph)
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
    overlay_graph: dict,
    overlay: dict,
) -> None:
    overlay["overlay_metadata"]["target_graph"]["graph_hash"] = (
        "sha256:" + "0" * 64
    )
    package_root = write_graph_package(tmp_path, overlay_graph)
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
    overlay_graph: dict,
    overlay: dict,
) -> None:
    overlay["nodes"]["unknown_node"] = {}
    package_root = write_graph_package(tmp_path, overlay_graph)
    write_overlay(package_root, overlay)
    with pytest.raises(OverlayValidationError) as raised:
        PolicyGraph.load(package_root)
    assert any(
        issue.code == "overlay_node_missing"
        and issue.path == "$.nodes.unknown_node"
        for issue in raised.value.issues
    )


def test_overlay_schema_failure_has_stable_issue(
    overlay_graph: dict,
    overlay: dict,
) -> None:
    overlay["nodes"][OVERLAY_NODE_ID]["prompt"] = "Not additive."
    with pytest.raises(OverlayValidationError) as raised:
        validate_overlay(overlay, overlay_graph)
    assert any(
        issue.code == "schema_additionalProperties"
        and issue.path == f"$.nodes.{OVERLAY_NODE_ID}"
        for issue in raised.value.issues
    )


def test_overlay_accepts_a_model_config_with_an_optional_alias(
    overlay_graph: dict,
    overlay: dict,
) -> None:
    for config in ({"model": "m"}, {"model": "m", "alias": "fast"}):
        overlay["nodes"][OVERLAY_NODE_ID] = {"model_config": config}
        validate_overlay(overlay, overlay_graph)


@pytest.mark.parametrize("invalid", [
    {"model_profile": "executor"},
    {"model_config": "m"},
    {"model_config": {"alias": "fast"}},
    {"model_config": {"model": "m", "profile": "executor"}},
    {"model_config": {"model": "m", "alias": ""}},
])
def test_overlay_rejects_invalid_model_selection(
    overlay_graph: dict,
    overlay: dict,
    invalid: dict,
) -> None:
    overlay["nodes"][OVERLAY_NODE_ID] = invalid
    with pytest.raises(OverlayValidationError):
        validate_overlay(overlay, overlay_graph)


def test_overlay_accepts_a_hook_model_config(
    overlay_graph: dict,
    overlay: dict,
) -> None:
    slot = {"hook_class": "hooks/runtime_hooks.py:PreRunHook", "max_attempts": 1}
    for config in ({"model": "m"}, {"model": "m", "alias": "fast"}):
        overlay["hooks"] = {"pre_run": {**slot, "model_config": config}}
        overlay["nodes"][OVERLAY_NODE_ID] = {"hooks": {"pre_node": {**slot, "model_config": config}}}
        validate_overlay(overlay, overlay_graph)


@pytest.mark.parametrize("invalid", [
    "m",
    {"alias": "fast"},
    {"model": "m", "profile": "executor"},
    {"model": "m", "alias": ""},
])
def test_overlay_rejects_invalid_hook_model_config(
    overlay_graph: dict,
    overlay: dict,
    invalid: object,
) -> None:
    overlay["hooks"] = {"pre_run": {
        "hook_class": "hooks/runtime_hooks.py:PreRunHook", "max_attempts": 1, "model_config": invalid,
    }}
    with pytest.raises(OverlayValidationError):
        validate_overlay(overlay, overlay_graph)


def test_overlay_rejects_unknown_hook_phase(
    overlay_graph: dict,
    overlay: dict,
) -> None:
    overlay["hooks"] = {
        "before_node": "hooks/runtime_hooks.py:BeforeNodeHook"
    }
    with pytest.raises(OverlayValidationError) as raised:
        validate_overlay(overlay, overlay_graph)
    assert any(
        issue.code == "schema_additionalProperties"
        and issue.path == "$.hooks"
        for issue in raised.value.issues
    )


def test_policy_graph_rejects_missing_hook_source(
    tmp_path: Path,
    overlay_graph: dict,
    overlay: dict,
) -> None:
    overlay["hooks"] = {
        "pre_run": {
            "hook_class": "hooks/missing.py:PreRunHook",
            "max_attempts": 3,
        }
    }
    package_root = write_graph_package(tmp_path, overlay_graph)
    write_overlay(package_root, overlay)
    with pytest.raises(ValueError, match="source does not exist"):
        PolicyGraph.load(package_root)


def test_policy_graph_rejects_hook_path_traversal(
    tmp_path: Path,
    overlay_graph: dict,
    overlay: dict,
) -> None:
    overlay["hooks"] = {
        "pre_run": {
            "hook_class": "hooks/../runtime_hooks.py:PreRunHook",
            "max_attempts": 3,
        }
    }
    package_root = write_graph_package(tmp_path, overlay_graph)
    write_overlay(package_root, overlay)

    with pytest.raises(ValueError, match="unsafe source path"):
        PolicyGraph.load(package_root)


def test_unresolvable_tool_symbol_is_rejected_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must name a BaseTool"):
        create_workspace(
            tmp_path,
            entries=["with_tool"],
            nodes={"with_tool": synthetic_node("process")},
            node_local_tools={"with_tool": ["tools/runtime_tools.py:missing_tool"]},
            tools_module=TOOLS_MODULE,
        )


def test_duplicate_tool_reference_in_one_node_is_rejected_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="listed more than once"):
        create_workspace(
            tmp_path,
            entries=["with_tool"],
            nodes={"with_tool": synthetic_node("process")},
            node_local_tools={
                "with_tool": [
                    "tools/runtime_tools.py:double",
                    {"tool_reference": "tools/runtime_tools.py:double", "max_call_cnt": 1},
                ]
            },
            tools_module=TOOLS_MODULE,
        )


def test_tool_limits_must_be_positive_integers(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        create_workspace(
            tmp_path,
            entries=["with_tool"],
            nodes={"with_tool": synthetic_node("process")},
            node_local_tools={
                "with_tool": [{"tool_reference": "tools/runtime_tools.py:double", "max_call_cnt": 0}]
            },
            tools_module=TOOLS_MODULE,
        )


def test_missing_tool_source_is_rejected_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="source does not exist"):
        create_workspace(
            tmp_path,
            entries=["with_tool"],
            nodes={"with_tool": synthetic_node("process")},
            node_local_tools={"with_tool": ["tools/missing.py:some_tool"]},
            tools_module=TOOLS_MODULE,
        )


def test_tool_path_traversal_is_rejected_at_load(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unsafe source path"):
        create_workspace(
            tmp_path,
            entries=["with_tool"],
            nodes={"with_tool": synthetic_node("process")},
            node_local_tools={"with_tool": ["tools/../runtime_tools.py:double"]},
            tools_module=TOOLS_MODULE,
        )


def test_mcp_reference_must_be_server_and_tool_name_not_a_path(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        create_workspace(
            tmp_path,
            entries=["with_tool"],
            nodes={"with_tool": synthetic_node("process")},
            node_mcp_tools={"with_tool": ["tools/server.py:compute_net_pay"]},
        )
