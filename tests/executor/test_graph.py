import shutil
from pathlib import Path

import pytest

import executor.validation as validation_module
from executor.graph import PolicyGraph
from executor.validation import ValidationError
from tests.executor.runtime_helpers import node as synthetic_node, write_package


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
