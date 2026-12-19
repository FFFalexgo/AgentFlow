import copy
import json
import shutil
from pathlib import Path

import pytest

import executor.validation as validation_module
from executor.graph import PolicyGraph
from executor.tool import ToolConfig
from executor.validation import ValidationError, canonical_graph_hash
from tests.executor.runtime_helpers import (
    graph_document,
    node as synthetic_node,
    overlay_document,
    write_graph_package,
    write_overlay,
    write_package,
)

NODE_ID = "check_a"
HOOK_MODULE = '''
from executor.hook import HookResult, NodeHook


class PreNodeHook(NodeHook):
    def attempt(self):
        return HookResult()
'''
TOOLS_MODULE = '''
from langchain_core.tools import tool


@tool("noop")
def noop() -> str:
    """Do nothing."""

    return "ok"
'''


@pytest.fixture
def graph() -> dict:
    return graph_document(
        entries=[NODE_ID],
        nodes={NODE_ID: synthetic_node("process")},
    )


@pytest.fixture
def overlay(graph: dict) -> dict:
    return overlay_document(graph, NODE_ID)


def synthetic_package(tmp_path: Path) -> Path:
    """Write a minimal, throwaway policy package with one process node."""

    return write_package(
        tmp_path,
        entries=["process_a"],
        nodes={"process_a": synthetic_node("process")},
        hook_classes={},
    )


def test_policy_graph_exposes_identity_and_isolated_nodes(tmp_path: Path) -> None:
    graph = PolicyGraph.load(synthetic_package(tmp_path))
    assert graph.policy_id == "runtime_test_policy"
    assert graph.graph_id == "runtime_test_graph"
    assert graph.graph_version == "1.0.0"
    assert graph.graph_hash.startswith("sha256:")
    assert graph.entry_nodes == ("process_a",)
    node = graph.node("process_a")
    node["prompt"] = "Changed"
    assert graph.node("process_a")["prompt"] != "Changed"


def test_policy_graph_retains_source_path(tmp_path: Path) -> None:
    package_root = synthetic_package(tmp_path)
    graph = PolicyGraph.load(package_root)
    assert graph.package_root == package_root.resolve()
    assert graph.graph_path == package_root.resolve() / "graph.json"
    assert graph.memory_template_path == package_root.resolve() / "memory.json"
    assert graph.skills_directory == package_root.resolve() / "skills"
    assert graph.overlay_path == package_root.resolve() / "overlay.json"


def test_policy_graph_reads_each_source_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    package_root = synthetic_package(tmp_path)
    read_counts: dict[Path, int] = {}
    original_reader = validation_module.Path.read_text

    def counted_reader(path: Path, encoding: str | None = None) -> str:
        read_counts[path] = read_counts.get(path, 0) + 1
        return original_reader(path, encoding=encoding)

    monkeypatch.setattr(validation_module.Path, "read_text", counted_reader)
    graph_path = package_root.resolve() / "graph.json"
    overlay_path = package_root.resolve() / "overlay.json"
    PolicyGraph.load(package_root)
    assert read_counts[graph_path] == 1
    assert read_counts[overlay_path] == 1


def test_policy_graph_rejects_non_object_graph(tmp_path: Path) -> None:
    package_root = synthetic_package(tmp_path)
    (package_root / "graph.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValidationError) as raised:
        PolicyGraph.load(package_root)
    assert raised.value.issues[0].code == "schema_type"


@pytest.mark.parametrize("missing_name", ["graph.json", "memory.json"])
def test_policy_graph_requires_named_package_files(
    tmp_path: Path,
    missing_name: str,
) -> None:
    package_root = synthetic_package(tmp_path)
    (package_root / missing_name).unlink()
    with pytest.raises(ValueError, match=missing_name):
        PolicyGraph.load(package_root)


def test_policy_graph_rejects_non_directory_skills_path(
    tmp_path: Path,
) -> None:
    package_root = synthetic_package(tmp_path)
    (package_root / "skills").write_text("invalid\n", encoding="utf-8")
    with pytest.raises(ValueError, match="skills must be a directory"):
        PolicyGraph.load(package_root)


def test_policy_graph_accepts_missing_empty_and_nested_resources(
    tmp_path: Path,
) -> None:
    package_root = synthetic_package(tmp_path)
    resources = package_root / "resources"
    if resources.exists():
        shutil.rmtree(resources)
    assert PolicyGraph.load(package_root).resources_directory is None
    resources.mkdir()
    assert PolicyGraph.load(package_root).resources_directory == resources
    nested = resources / "tables" / "limits.csv"
    nested.parent.mkdir()
    nested.write_text("year,limit\n2026,1\n", encoding="utf-8")
    assert PolicyGraph.load(package_root).resources_directory == resources


def test_policy_graph_rejects_non_directory_resources(tmp_path: Path) -> None:
    package_root = synthetic_package(tmp_path)
    resources = package_root / "resources"
    # Remove the existing resources directory and replace it with a file
    if resources.is_dir():
        shutil.rmtree(resources)
    resources.write_text("invalid\n", encoding="utf-8")
    with pytest.raises(ValueError, match="resources must be a real directory"):
        PolicyGraph.load(package_root)


def test_package_overlay_declares_hooks_local_tools_and_mcp_tools(tmp_path: Path) -> None:
    package = write_package(
        tmp_path,
        entries=[NODE_ID],
        nodes={NODE_ID: synthetic_node("process")},
        node_hook_classes={NODE_ID: {"pre_node": "hooks/runtime_hooks.py:PreNodeHook"}},
        hook_module=HOOK_MODULE,
        node_local_tools={NODE_ID: ["tools/runtime_tools.py:noop"]},
        tools_module=TOOLS_MODULE,
        node_mcp_tools={NODE_ID: ["calc:add"]},
    )

    graph = PolicyGraph.load(package)

    assert graph.node_hooks(NODE_ID)
    assert graph.node_local_tools(NODE_ID) == ("tools/runtime_tools.py:noop",)
    assert graph.node_mcp_tools(NODE_ID) == ("calc:add",)
    assert graph.local_tool_references() == ("tools/runtime_tools.py:noop",)
    assert graph.mcp_tool_references() == ("calc:add",)


def test_node_tool_configs_default_to_unlimited(tmp_path: Path) -> None:
    package = write_package(
        tmp_path,
        entries=[NODE_ID],
        nodes={NODE_ID: synthetic_node("process")},
        node_local_tools={
            NODE_ID: [
                "tools/runtime_tools.py:noop",
                {"tool_reference": "tools/runtime_tools.py:other", "max_call_cnt": 2},
            ]
        },
        tools_module=TOOLS_MODULE + '\n\n@tool("other")\ndef other() -> str:\n    """Do nothing."""\n    return "ok"\n',
        node_mcp_tools={NODE_ID: [{"tool_reference": "calc:add", "max_call_cnt": None}]},
    )

    graph = PolicyGraph.load(package)

    assert graph.node_local_tool_configs(NODE_ID) == {
        "tools/runtime_tools.py:noop": ToolConfig("tools/runtime_tools.py:noop"),
        "tools/runtime_tools.py:other": ToolConfig("tools/runtime_tools.py:other", 2),
    }
    assert graph.node_mcp_tool_configs(NODE_ID) == {"calc:add": ToolConfig("calc:add")}


def test_node_model_config_reads_the_model_and_optional_alias(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    overlay["nodes"] = {
        NODE_ID: {"model_config": {"model": "m", "alias": "fast"}},
    }
    package_root = write_graph_package(tmp_path / "with_alias", graph)
    write_overlay(package_root, overlay)
    assert PolicyGraph.load(package_root).node_model_config(NODE_ID) == {"model": "m", "alias": "fast"}

    overlay["nodes"] = {NODE_ID: {"model_config": {"model": "m"}}}
    package_root = write_graph_package(tmp_path / "base", graph)
    write_overlay(package_root, overlay)
    assert PolicyGraph.load(package_root).node_model_config(NODE_ID) == {"model": "m"}

    overlay["nodes"] = {NODE_ID: {"guidance": "Only guidance."}}
    package_root = write_graph_package(tmp_path / "none", graph)
    write_overlay(package_root, overlay)
    assert PolicyGraph.load(package_root).node_model_config(NODE_ID) is None


def test_overlay_loader_rejects_non_object_json(
    tmp_path: Path,
    graph: dict,
) -> None:
    package_root = write_graph_package(tmp_path, graph)
    path = package_root / "overlay.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValidationError) as raised:
        PolicyGraph.load(package_root)
    assert (
        raised.value.issues[0].code == "schema_type"
        and raised.value.issues[0].path == "$"
    )


def test_reference_resolution_is_deterministic_and_non_mutating(
    tmp_path: Path,
    graph: dict,
    overlay: dict,
) -> None:
    new_ref = "reference://new@1"
    overlay["nodes"][NODE_ID]["knowledge_refs"] = [{"ref": new_ref}]
    overlay_before = copy.deepcopy(overlay)
    package_root = write_graph_package(tmp_path, graph)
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
    package_root = write_graph_package(tmp_path, graph)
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
