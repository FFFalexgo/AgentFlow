from pathlib import Path

import pytest

import policy_graph_executor.validation as validation_module
from policy_graph_executor.graph import PolicyGraph
from policy_graph_executor.validation import ValidationError

ROOT = Path(__file__).resolve().parents[2]


def test_policy_graph_exposes_identity_and_isolated_nodes() -> None:
    graph = PolicyGraph.load(ROOT / "schema" / "graph.example.json")
    assert graph.policy_id == "paystub"
    assert graph.graph_id == "paystub_ei_validation"
    assert graph.graph_version == "2.0.0"
    assert graph.graph_hash.startswith("sha256:")
    assert graph.entry_nodes == ("extract_fields",)
    node = graph.node("extract_fields")
    node["prompt"] = "Changed"
    assert graph.node("extract_fields")["prompt"] != "Changed"


def test_policy_graph_retains_source_path(tmp_path: Path) -> None:
    path = ROOT / "schema" / "graph.example.json"
    graph = PolicyGraph.load(path)
    assert graph.graph_path == path


def test_policy_graph_reads_each_source_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read_counts: dict[Path, int] = {}
    original_reader = validation_module.Path.read_text

    def counted_reader(path: Path, encoding: str | None = None) -> str:
        read_counts[path] = read_counts.get(path, 0) + 1
        return original_reader(path, encoding=encoding)

    monkeypatch.setattr(validation_module.Path, "read_text", counted_reader)
    graph_path = ROOT / "schema" / "graph.example.json"
    overlay_path = ROOT / "schema" / "overlay.example.json"
    PolicyGraph.load(graph_path, overlay_path=overlay_path)
    assert read_counts[graph_path] == 1
    assert read_counts[overlay_path] == 1


def test_policy_graph_rejects_non_object_graph(tmp_path: Path) -> None:
    path = tmp_path / "graph.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValidationError) as raised:
        PolicyGraph.load(path)
    assert raised.value.issues[0].code == "schema_type"
