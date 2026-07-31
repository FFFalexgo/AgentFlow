import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from policy_graph_executor.graph import PolicyGraph
from policy_graph_executor.workspace import (
    ExecutionWorkspace,
    WorkspaceConfig,
    WorkspaceError,
)

ROOT = Path(__file__).resolve().parents[2]


def workspace_config(
    tmp_path: Path,
    execution_id: str = "execution_001",
    graph: PolicyGraph | None = None,
) -> WorkspaceConfig:
    inputs = tmp_path / "source-inputs"
    inputs.mkdir()
    (inputs / "case.md").write_text("# Case\n", encoding="utf-8")
    memory = tmp_path / "graph-construction" / "memory.md"
    memory.parent.mkdir()
    memory.write_bytes((ROOT / "schema" / "memory.template.md").read_bytes())
    return WorkspaceConfig(
        runtime_root=tmp_path / "runtime",
        graph=graph or PolicyGraph.load(ROOT / "schema" / "graph.example.json"),
        memory_source_path=memory,
        execution_id=execution_id,
        inputs_source_directory=inputs,
        created_at=datetime(2026, 7, 29, 12, 0, tzinfo=timezone.utc),
    )


def overlay_path(tmp_path: Path, graph: PolicyGraph) -> tuple[Path, bytes]:
    overlay = {
        "overlay_metadata": {
            "overlay_id": "workspace_overlay",
            "version": "1.0.0",
            "target_graph": {
                "graph_id": graph.graph_id,
                "graph_hash": graph.graph_hash,
            },
        },
        "nodes": {},
    }
    path = tmp_path / "overlay.json"
    content = (
        json.dumps(overlay, indent=4, ensure_ascii=False).replace("\n", "\r\n")
        + "\r\n"
    ).encode("utf-8")
    path.write_bytes(content)
    return path, content


def test_initialize_returns_complete_execution_aggregate(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    workspace = ExecutionWorkspace.initialize(config)
    paths = workspace.paths
    assert workspace.execution_id == config.execution_id
    assert workspace.graph is config.graph
    assert workspace.history.graph is workspace.graph
    assert workspace.history.path == paths.node_history
    assert paths.root == (
        config.runtime_root / config.graph.policy_id / config.execution_id
    )
    assert paths.agents.is_file()
    assert (paths.inputs / "case.md").read_text(encoding="utf-8") == "# Case\n"
    assert workspace.history.entries == ()
    assert workspace.history.document["history_metadata"]["created_at"] == (
        "2026-07-29T12:00:00Z"
    )
    memory = paths.memory.read_bytes()
    template = config.memory_source_path.read_bytes()
    assert memory == template.replace(
        b"<execution_id>",
        config.execution_id.encode("utf-8"),
    )


def test_workspace_omits_overlay_when_not_supplied(tmp_path: Path) -> None:
    workspace = ExecutionWorkspace.initialize(workspace_config(tmp_path))
    assert workspace.paths.overlay is None
    assert not (workspace.paths.root / "overlay.json").exists()


def test_workspace_preserves_valid_overlay_bytes(tmp_path: Path) -> None:
    base_graph = PolicyGraph.load(ROOT / "schema" / "graph.example.json")
    source_path, source_bytes = overlay_path(tmp_path, base_graph)
    graph = PolicyGraph.load(
        ROOT / "schema" / "graph.example.json",
        overlay_path=source_path,
    )
    config = workspace_config(tmp_path, graph=graph)
    workspace = ExecutionWorkspace.initialize(config)
    assert workspace.paths.overlay is not None
    assert workspace.paths.overlay.read_bytes() == source_bytes
    loaded = ExecutionWorkspace.load(
        workspace.paths.root,
        execution_id=workspace.execution_id,
    )
    assert loaded.graph.has_overlay
    assert loaded.graph.overlay_path == loaded.paths.overlay


def test_workspace_initialization_does_not_modify_sources(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    memory_before = config.memory_source_path.read_bytes()
    input_before = (config.inputs_source_directory / "case.md").read_bytes()
    graph_before = config.graph.graph_path.read_bytes()
    ExecutionWorkspace.initialize(config)
    assert config.graph.graph_path.read_bytes() == graph_before
    assert config.memory_source_path.read_bytes() == memory_before
    assert (
        config.inputs_source_directory / "case.md"
    ).read_bytes() == input_before


def test_existing_workspace_is_not_overwritten(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    ExecutionWorkspace.initialize(config)
    with pytest.raises(WorkspaceError, match="already exists"):
        ExecutionWorkspace.initialize(config)


@pytest.mark.parametrize("execution_id", ["../escape", "nested/path", ".", ""])
def test_execution_id_must_be_a_safe_path_segment(
    tmp_path: Path,
    execution_id: str,
) -> None:
    config = workspace_config(tmp_path, execution_id=execution_id)
    with pytest.raises(WorkspaceError, match="safe path segment"):
        ExecutionWorkspace.initialize(config)


def test_memory_without_execution_placeholder_leaves_no_partial_workspace(
    tmp_path: Path,
) -> None:
    config = workspace_config(tmp_path)
    malformed = tmp_path / "malformed" / "memory.md"
    malformed.parent.mkdir()
    malformed.write_text("# Runtime Memory\n", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="one <execution_id> placeholder"):
        ExecutionWorkspace.initialize(
            replace(config, memory_source_path=malformed)
        )
    assert not (
        config.runtime_root / config.graph.policy_id / config.execution_id
    ).exists()


def test_missing_graph_memory_is_rejected_without_partial_workspace(
    tmp_path: Path,
) -> None:
    config = workspace_config(tmp_path)
    missing = tmp_path / "missing" / "memory.md"
    with pytest.raises(FileNotFoundError):
        ExecutionWorkspace.initialize(
            replace(config, memory_source_path=missing)
        )
    assert not (
        config.runtime_root / config.graph.policy_id / config.execution_id
    ).exists()


def test_memory_source_filename_is_not_significant(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    wrongly_named = tmp_path / "graph-construction" / "memory-template.md"
    wrongly_named.write_bytes(config.memory_source_path.read_bytes())
    workspace = ExecutionWorkspace.initialize(
        replace(config, memory_source_path=wrongly_named)
    )
    assert workspace.paths.memory.is_file()


def test_load_reconstructs_workspace_graph_and_history(tmp_path: Path) -> None:
    initialized = ExecutionWorkspace.initialize(workspace_config(tmp_path))
    loaded = ExecutionWorkspace.load(
        initialized.paths.root,
        execution_id=initialized.execution_id,
    )
    assert loaded is not initialized
    assert loaded.graph.graph_hash == initialized.graph.graph_hash
    assert loaded.history.document == initialized.history.document
    assert loaded.history.graph is loaded.graph
    assert loaded.paths == initialized.paths


def test_load_rejects_mismatched_workspace_directory(tmp_path: Path) -> None:
    initialized = ExecutionWorkspace.initialize(workspace_config(tmp_path))
    with pytest.raises(WorkspaceError, match="does not match execution ID"):
        ExecutionWorkspace.load(
            initialized.paths.root,
            execution_id="another_execution",
        )


def test_load_rejects_mismatched_policy_directory(tmp_path: Path) -> None:
    initialized = ExecutionWorkspace.initialize(workspace_config(tmp_path))
    wrong_policy_root = tmp_path / "wrong_policy" / initialized.execution_id
    wrong_policy_root.parent.mkdir()
    initialized.paths.root.rename(wrong_policy_root)
    with pytest.raises(WorkspaceError, match="does not match graph policy ID"):
        ExecutionWorkspace.load(
            wrong_policy_root,
            execution_id=initialized.execution_id,
        )


def test_workspace_does_not_parse_memory_markdown(tmp_path: Path) -> None:
    config = workspace_config(tmp_path)
    source = tmp_path / "unstructured-memory.txt"
    content = b"Any future format\r\nRun: <execution_id>\r\nGraph: unrelated\r\n"
    source.write_bytes(content)
    workspace = ExecutionWorkspace.initialize(
        replace(config, memory_source_path=source)
    )
    assert workspace.paths.memory.read_bytes() == content.replace(
        b"<execution_id>",
        config.execution_id.encode("utf-8"),
    )
