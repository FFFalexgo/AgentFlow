"""Shared hook identity naming (src/executor/hook_utils.py)."""

from executor.hook_utils import format_hook_id


def test_format_hook_id_includes_node_id_when_present() -> None:
    assert format_hook_id("pre_node", "check_a") == "pre_node.check_a"


def test_format_hook_id_omits_node_id_for_graph_hooks() -> None:
    assert format_hook_id("pre_run", None) == "pre_run"
