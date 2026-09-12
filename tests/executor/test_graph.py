import shutil
from pathlib import Path

import pytest

import executor.validation as validation_module
from executor.graph import PolicyGraph
from executor.validation import ValidationError

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "dlmlfraud_124_paystub_test" / "package"


def test_policy_graph_exposes_identity_and_isolated_nodes() -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    assert graph.policy_id == "dlmlfraud_124_paystub"
    assert graph.graph_id == "dlmlfraud_124_paystub"
    assert graph.graph_version == "1.0.0"
    assert graph.graph_hash.startswith("sha256:")
    assert graph.entry_nodes == ("base_pay_check",)
    node = graph.node("base_pay_check")
    node["prompt"] = "Changed"
    assert graph.node("base_pay_check")["prompt"] != "Changed"


def test_policy_graph_retains_source_path() -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    assert graph.package_root == POLICY_PACKAGE.resolve()
    assert graph.graph_path == POLICY_PACKAGE.resolve() / "graph.json"
    assert graph.memory_template_path == POLICY_PACKAGE.resolve() / "memory.md"
    assert graph.skills_directory == POLICY_PACKAGE.resolve() / "skills"
    assert graph.overlay_path == POLICY_PACKAGE.resolve() / "overlay.json"


def test_policy_graph_reads_each_source_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read_counts: dict[Path, int] = {}
    original_reader = validation_module.Path.read_text

    def counted_reader(path: Path, encoding: str | None = None) -> str:
        read_counts[path] = read_counts.get(path, 0) + 1
        return original_reader(path, encoding=encoding)

    monkeypatch.setattr(validation_module.Path, "read_text", counted_reader)
    graph_path = POLICY_PACKAGE.resolve() / "graph.json"
    overlay_path = POLICY_PACKAGE.resolve() / "overlay.json"
    PolicyGraph.load(POLICY_PACKAGE)
    assert read_counts[graph_path] == 1
    assert read_counts[overlay_path] == 1


def test_policy_graph_rejects_non_object_graph(tmp_path: Path) -> None:
    package_root = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    (package_root / "graph.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValidationError) as raised:
        PolicyGraph.load(package_root)
    assert raised.value.issues[0].code == "schema_type"


@pytest.mark.parametrize("missing_name", ["graph.json", "memory.md"])
def test_policy_graph_requires_named_package_files(
    tmp_path: Path,
    missing_name: str,
) -> None:
    package_root = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    (package_root / missing_name).unlink()
    with pytest.raises(ValueError, match=missing_name):
        PolicyGraph.load(package_root)


def test_policy_graph_rejects_non_directory_skills_path(
    tmp_path: Path,
) -> None:
    package_root = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    (package_root / "skills").write_text("invalid\n", encoding="utf-8")
    with pytest.raises(ValueError, match="skills must be a directory"):
        PolicyGraph.load(package_root)


def test_policy_graph_accepts_missing_empty_and_nested_resources(
    tmp_path: Path,
) -> None:
    package_root = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    # Remove resources if it exists to test the missing case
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
    package_root = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    resources = package_root / "resources"
    # Remove the existing resources directory and replace it with a file
    if resources.is_dir():
        shutil.rmtree(resources)
    resources.write_text("invalid\n", encoding="utf-8")
    with pytest.raises(ValueError, match="resources must be a real directory"):
        PolicyGraph.load(package_root)
