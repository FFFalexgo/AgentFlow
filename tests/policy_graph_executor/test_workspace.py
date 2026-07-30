import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from policy_graph_executor.validation import canonical_graph_hash, load_and_validate_graph
from policy_graph_executor.workspace import WorkspaceConfig, WorkspaceError, initialize_workspace, instantiate_memory, validate_workspace

ROOT = Path(__file__).resolve().parents[2]


def workspace_config(tmp_path: Path, execution_id: str = "execution_001") -> WorkspaceConfig:
    inputs = tmp_path / "source-inputs"
    inputs.mkdir()
    (inputs / "case.md").write_text("# Case\n", encoding="utf-8")
    memory = tmp_path / "graph-construction" / "memory.md"
    memory.parent.mkdir()
    memory.write_bytes((ROOT / "schema" / "memory.template.md").read_bytes())
    return WorkspaceConfig(
        runtime_root=tmp_path / "runtime",
        graph_path=ROOT / "schema" / "graph.example.json",
        memory_path=memory,
        execution_id=execution_id,
        inputs_path=inputs,
        created_at=datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc),
    )


def test_initialize_workspace_creates_valid_contract_files(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    paths = initialize_workspace(config)
    graph = load_and_validate_graph(paths.graph)
    history = json.loads(paths.node_history.read_text(encoding="utf-8"))
    assert paths.root == config.runtime_root / graph["graph_metadata"]["policy_id"] / config.execution_id
    assert paths.agents.is_file()
    assert (paths.inputs / "case.md").read_text(encoding="utf-8") == "# Case\n"
    assert history["entries"] == []
    assert history["history_metadata"]["graph_hash"] == canonical_graph_hash(graph)
    assert history["history_metadata"]["created_at"] == "2026-07-29T12:00:00Z"
    memory = paths.memory.read_bytes()
    template = config.memory_path.read_bytes()
    assert memory == template.replace(b"<execution_id>", config.execution_id.encode("utf-8"))
    validate_workspace(paths, execution_id=config.execution_id)


def test_workspace_initialization_does_not_modify_sources(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    graph_before = config.graph_path.read_bytes()
    memory_before = config.memory_path.read_bytes()
    input_before = (config.inputs_path / "case.md").read_bytes()
    initialize_workspace(config)
    assert config.graph_path.read_bytes() == graph_before
    assert config.memory_path.read_bytes() == memory_before
    assert (config.inputs_path / "case.md").read_bytes() == input_before


def test_existing_workspace_is_not_overwritten(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    initialize_workspace(config)
    with pytest.raises(WorkspaceError, match="already exists"):
        initialize_workspace(config)


@pytest.mark.parametrize("execution_id", ["../escape", "nested/path", ".", ""])
def test_execution_id_must_be_a_safe_path_segment(tmp_path: Path, execution_id: str) -> None:
    config = workspace_config(tmp_path, execution_id=execution_id)
    with pytest.raises(WorkspaceError, match="safe path segment"):
        initialize_workspace(config)


def test_malformed_graph_memory_is_rejected_without_partial_workspace(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    malformed = tmp_path / "malformed" / "memory.md"
    malformed.parent.mkdir()
    malformed.write_text("# Runtime Memory\n", encoding="utf-8")
    bad_config = WorkspaceConfig(
        runtime_root=config.runtime_root,
        graph_path=config.graph_path,
        memory_path=malformed,
        execution_id=config.execution_id,
        inputs_path=config.inputs_path,
    )
    with pytest.raises(WorkspaceError, match="must contain"):
        initialize_workspace(bad_config)
    assert not (config.runtime_root / "paystub" / config.execution_id).exists()


def test_missing_graph_memory_is_rejected_without_partial_workspace(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    missing_config = WorkspaceConfig(
        runtime_root=config.runtime_root,
        graph_path=config.graph_path,
        memory_path=tmp_path / "missing" / "memory.md",
        execution_id=config.execution_id,
        inputs_path=config.inputs_path,
    )
    with pytest.raises(WorkspaceError, match="Cannot load graph-bound memory.md"):
        initialize_workspace(missing_config)
    assert not (config.runtime_root / "paystub" / config.execution_id).exists()


def test_graph_bound_memory_file_must_be_named_memory_md(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    wrongly_named = tmp_path / "graph-construction" / "memory-template.md"
    wrongly_named.write_bytes(config.memory_path.read_bytes())
    wrong_name_config = WorkspaceConfig(
        runtime_root=config.runtime_root,
        graph_path=config.graph_path,
        memory_path=wrongly_named,
        execution_id=config.execution_id,
        inputs_path=config.inputs_path,
    )
    with pytest.raises(WorkspaceError, match="must be named memory.md"):
        initialize_workspace(wrong_name_config)


def test_memory_metadata_fields_must_be_unique() -> None:
    template = """# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: old
- Execution ID: duplicate
- Graph ID: old

## Agent working memory
"""
    with pytest.raises(WorkspaceError, match="exactly once"):
        instantiate_memory(template, execution_id="execution_001", graph_id="graph")


def test_graph_memory_must_match_graph() -> None:
    template = (ROOT / "schema" / "memory.template.md").read_text(encoding="utf-8")
    with pytest.raises(WorkspaceError, match="does not match runtime graph"):
        instantiate_memory(template, execution_id="execution_001", graph_id="another_graph")


def test_graph_memory_requires_execution_placeholder() -> None:
    template = (ROOT / "schema" / "memory.template.md").read_text(encoding="utf-8").replace("<execution_id>", "existing_execution")
    with pytest.raises(WorkspaceError, match="must contain `<execution_id>`"):
        instantiate_memory(template, execution_id="execution_001", graph_id="paystub_ei_validation")


def test_memory_instantiation_preserves_line_endings_and_trailing_content() -> None:
    template = (
        "# Runtime Memory\r\n"
        "\r\n"
        "## Metadata\r\n"
        "\r\n"
        "- Memory format: `1.0.0`\r\n"
        "- Execution ID: `<execution_id>`\r\n"
        "- Graph ID: `graph`\r\n"
        "\r\n"
        "## Agent working memory\r\n"
        "\r\n"
        "Keep this trailing content.\r\n"
        "\r\n"
    )
    memory = instantiate_memory(template, execution_id="execution_001", graph_id="graph")
    assert memory == template.replace("<execution_id>", "execution_001")
