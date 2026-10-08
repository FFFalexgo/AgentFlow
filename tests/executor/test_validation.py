import copy
import json
from pathlib import Path

import pytest

from executor.validation import GraphValidationError, canonical_graph_hash, validate_graph

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def graph() -> dict:
    return json.loads((ROOT / "schema" / "graph.example.json").read_text(encoding="utf-8"))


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
