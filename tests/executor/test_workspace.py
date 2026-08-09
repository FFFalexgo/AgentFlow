import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

import executor.workspace as workspace_module
from executor.graph import PolicyGraph
from executor.request import (
    RequestDocument,
    RunRequest,
)
from executor.workspace import ExecutionWorkspace, WorkspaceError

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub"


def create_inputs(tmp_path: Path, name: str = "source-inputs") -> Path:
    inputs = tmp_path / name
    inputs.mkdir()
    (inputs / "case.md").write_text("# Case\n", encoding="utf-8")
    return inputs


def create_request(inputs: Path) -> RunRequest:
    return RunRequest(
        text="Review this case.",
        documents=(
            RequestDocument(
                name="case.md",
                media_type="text/markdown",
                value=inputs / "case.md",
            ),
        ),
        retain_documents=True,
    )


def initialize_workspace(
    tmp_path: Path,
    *,
    execution_id: str = "execution_001",
    graph: PolicyGraph | None = None,
    inputs: Path | None = None,
) -> ExecutionWorkspace:
    resolved_graph = graph or PolicyGraph.load(POLICY_PACKAGE)
    return ExecutionWorkspace.initialize(
        execution_id=execution_id,
        workspace_store_root=tmp_path / "runtime",
        request=create_request(inputs or create_inputs(tmp_path)),
        graph=resolved_graph,
    )


def test_initialize_returns_complete_execution_aggregate(tmp_path: Path) -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    inputs = create_inputs(tmp_path)
    before = datetime.now(timezone.utc)
    workspace = ExecutionWorkspace.initialize(
        execution_id="execution_001",
        workspace_store_root=str(tmp_path / "runtime"),
        request=create_request(inputs),
        graph=graph,
    )
    after = datetime.now(timezone.utc)

    assert workspace.execution_id == "execution_001"
    assert workspace.graph is graph
    assert workspace.history.graph is graph
    assert workspace.root == (
        tmp_path / "runtime" / graph.policy_id / "execution_001"
    )
    assert workspace.history.path == workspace.history_path
    assert workspace.agents_directory.is_dir()
    assert workspace.executor_prompt_path.is_file()
    assert workspace.audit_directory == workspace.root / "audit"
    assert workspace.raw_checkpoints_path == (
        workspace.audit_directory / "langgraph-checkpoints.sqlite"
    )
    assert workspace.skills_directory == graph.skills_directory
    assert not (workspace.root / "skills").exists()
    assert workspace.complete_marker_path.read_text(encoding="utf-8") == (
        ExecutionWorkspace.COMPLETE_MARKER_CONTENT
    )
    assert (workspace.request_files_directory / "case.md").read_text(
        encoding="utf-8"
    ) == "# Case\n"
    assert workspace.history.entries == ()

    created_at_text = workspace.history.document["history_metadata"][
        "created_at"
    ]
    created_at = datetime.fromisoformat(
        created_at_text.replace("Z", "+00:00")
    )
    assert before <= created_at <= after

    template = graph.memory_template_path.read_bytes()
    audit_directory = workspace.root / "audit"
    assert (audit_directory / "source-graph.json").read_bytes() == (
        graph.graph_path.read_bytes()
    )
    assert (audit_directory / "source-memory-template.md").read_bytes() == (
        template
    )
    assert workspace.memory_path.read_bytes() == template.replace(
        b"<execution_id>",
        b"execution_001",
    )
    assert {path.name for path in audit_directory.iterdir()} == {
        "source-graph.json",
        "source-memory-template.md",
        "source-overlay.json",
    }


def test_initialize_defaults_to_project_runtime_store(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default_store = tmp_path / "project-runtime"
    monkeypatch.setattr(
        workspace_module,
        "DEFAULT_WORKSPACE_STORE_ROOT",
        default_store,
    )
    graph = PolicyGraph.load(POLICY_PACKAGE)
    workspace = ExecutionWorkspace.initialize(
        execution_id="execution_001",
        request=create_request(create_inputs(tmp_path)),
        graph=graph,
    )

    assert workspace.root == (
        default_store / graph.policy_id / "execution_001"
    )


def test_workspace_preserves_optional_overlay_as_audit_only_source(
    tmp_path: Path,
) -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    workspace = initialize_workspace(tmp_path, graph=graph)

    audit_overlay_path = workspace.root / "audit" / "source-overlay.json"
    assert audit_overlay_path.read_bytes() == (
        graph.overlay_path.read_bytes()
    )
    assert not (workspace.root / "overlay.json").exists()
    loaded = ExecutionWorkspace.load(
        workspace.root,
        execution_id=workspace.execution_id,
        graph=graph,
    )
    assert loaded.graph is graph


def test_workspace_initialization_does_not_modify_sources(tmp_path: Path) -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    inputs = create_inputs(tmp_path)
    source_before = {
        path: path.read_bytes()
        for path in [
            graph.graph_path,
            graph.memory_template_path,
            inputs / "case.md",
        ]
    }
    ExecutionWorkspace.initialize(
        execution_id="execution_001",
        workspace_store_root=tmp_path / "runtime",
        request=create_request(inputs),
        graph=graph,
    )
    assert {path: path.read_bytes() for path in source_before} == source_before


@pytest.mark.parametrize("complete", [False, True])
def test_existing_workspace_is_not_overwritten(
    tmp_path: Path,
    complete: bool,
) -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    inputs = create_inputs(tmp_path)
    workspace_root = tmp_path / "runtime" / graph.policy_id / "execution_001"
    if complete:
        ExecutionWorkspace.initialize(
            execution_id="execution_001",
            workspace_store_root=tmp_path / "runtime",
            request=create_request(inputs),
            graph=graph,
        )
    else:
        workspace_root.mkdir(parents=True)
        (workspace_root / "diagnostic.txt").write_text(
            "Retain me.\n",
            encoding="utf-8",
        )

    with pytest.raises(WorkspaceError, match="already exists"):
        ExecutionWorkspace.initialize(
            execution_id="execution_001",
            workspace_store_root=tmp_path / "runtime",
            request=create_request(inputs),
            graph=graph,
        )
    if not complete:
        assert (workspace_root / "diagnostic.txt").is_file()


@pytest.mark.parametrize("execution_id", ["../escape", "nested/path", ".", ""])
def test_execution_id_must_be_a_safe_path_segment(
    tmp_path: Path,
    execution_id: str,
) -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    inputs = create_inputs(tmp_path)
    with pytest.raises(WorkspaceError, match="safe path segment"):
        ExecutionWorkspace.initialize(
            execution_id=execution_id,
            workspace_store_root=tmp_path / "runtime",
            request=create_request(inputs),
            graph=graph,
        )


def test_failed_initialization_retains_exact_incomplete_workspace(
    tmp_path: Path,
) -> None:
    package_root = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "policy-package",
    )
    (package_root / "memory.md").write_text(
        "# Runtime Memory\n",
        encoding="utf-8",
    )
    graph = PolicyGraph.load(package_root)
    inputs = create_inputs(tmp_path)
    expected_root = tmp_path / "runtime" / graph.policy_id / "execution_001"

    with pytest.raises(WorkspaceError) as raised:
        ExecutionWorkspace.initialize(
            execution_id="execution_001",
            workspace_store_root=tmp_path / "runtime",
            request=create_request(inputs),
            graph=graph,
        )
    assert str(expected_root) in str(raised.value)
    assert expected_root.is_dir()
    assert not (expected_root / ".complete").exists()
    assert (expected_root / "audit" / "source-graph.json").is_file()


def test_history_failure_leaves_workspace_without_complete_marker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    inputs = create_inputs(tmp_path)
    expected_root = tmp_path / "runtime" / graph.policy_id / "execution_001"

    def fail_history(*_: object, **__: object) -> None:
        raise RuntimeError("simulated history failure")

    monkeypatch.setattr(
        workspace_module.HistorySession,
        "initialize",
        fail_history,
    )
    with pytest.raises(WorkspaceError, match="simulated history failure"):
        ExecutionWorkspace.initialize(
            execution_id="execution_001",
            workspace_store_root=tmp_path / "runtime",
            request=create_request(inputs),
            graph=graph,
        )
    assert expected_root.is_dir()
    assert not (expected_root / ".complete").exists()


def test_workspace_creation_uses_no_staging_directory(tmp_path: Path) -> None:
    workspace = initialize_workspace(tmp_path)
    policy_root = workspace.root.parent
    assert [path.name for path in policy_root.iterdir()] == ["execution_001"]


def test_load_reconstructs_workspace_with_supplied_graph(tmp_path: Path) -> None:
    initialized = initialize_workspace(tmp_path)
    loaded = ExecutionWorkspace.load(
        initialized.root,
        execution_id=initialized.execution_id,
        graph=initialized.graph,
    )
    assert loaded is not initialized
    assert loaded.graph is initialized.graph
    assert loaded.history.document == initialized.history.document
    assert loaded.history.graph is loaded.graph
    assert loaded.root == initialized.root


@pytest.mark.parametrize("marker_content", [None, "", "incomplete\n"])
def test_load_rejects_workspace_without_valid_complete_marker(
    tmp_path: Path,
    marker_content: str | None,
) -> None:
    workspace = initialize_workspace(tmp_path)
    if marker_content is None:
        workspace.complete_marker_path.unlink()
    else:
        workspace.complete_marker_path.write_text(
            marker_content,
            encoding="utf-8",
        )
    with pytest.raises(WorkspaceError, match="incomplete"):
        ExecutionWorkspace.load(
            workspace.root,
            execution_id=workspace.execution_id,
            graph=workspace.graph,
        )


def test_load_rejects_mismatched_workspace_directory(tmp_path: Path) -> None:
    initialized = initialize_workspace(tmp_path)
    with pytest.raises(WorkspaceError, match="does not match execution ID"):
        ExecutionWorkspace.load(
            initialized.root,
            execution_id="another_execution",
            graph=initialized.graph,
        )


def test_load_rejects_audit_snapshot_mismatch_with_original_package(
    tmp_path: Path,
) -> None:
    initialized = initialize_workspace(tmp_path)
    second_package = shutil.copytree(
        POLICY_PACKAGE,
        tmp_path / "second-policy-package",
    )
    with (second_package / "graph.json").open("a", encoding="utf-8") as graph_file:
        graph_file.write("\n")
    second_graph = PolicyGraph.load(second_package)

    with pytest.raises(WorkspaceError, match="audit snapshot"):
        ExecutionWorkspace.load(
            initialized.root,
            execution_id=initialized.execution_id,
            graph=second_graph,
        )


def test_load_rejects_missing_file_even_with_complete_marker(
    tmp_path: Path,
) -> None:
    workspace = initialize_workspace(tmp_path)
    workspace.memory_path.unlink()
    with pytest.raises(WorkspaceError, match="paths are missing"):
        ExecutionWorkspace.load(
            workspace.root,
            execution_id=workspace.execution_id,
            graph=workspace.graph,
        )


def test_load_rejects_legacy_inputs_layout_clearly(tmp_path: Path) -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    root = tmp_path / "runtime" / graph.policy_id / "execution_001"
    (root / "inputs").mkdir(parents=True)
    (root / ".complete").write_text(
        ExecutionWorkspace.COMPLETE_MARKER_CONTENT,
        encoding="utf-8",
    )

    with pytest.raises(WorkspaceError, match="Unsupported legacy workspace"):
        ExecutionWorkspace.load(
            root,
            execution_id="execution_001",
            graph=graph,
        )


def test_load_restores_custom_skill_source_configuration(
    tmp_path: Path,
) -> None:
    source = tmp_path / "custom-skills"
    skill = source / "required"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text(
        "---\nname: required\ndescription: Required skill.\n---\n",
        encoding="utf-8",
    )
    graph = PolicyGraph.load(POLICY_PACKAGE)
    workspace = ExecutionWorkspace.initialize(
        execution_id="execution_001",
        workspace_store_root=tmp_path / "runtime",
        request=create_request(create_inputs(tmp_path)),
        graph=graph,
        skill_directories={"skill://required@1": source},
    )

    loaded = ExecutionWorkspace.load(
        workspace.root,
        execution_id=workspace.execution_id,
        graph=graph,
        skill_directories={"skill://required@1": source},
    )

    assert loaded.skill_directories == {
        "skill://required@1": source.resolve()
    }
    assert not (loaded.root / "skills").exists()


def test_resources_are_copied_once_and_loaded_from_workspace(
    tmp_path: Path,
) -> None:
    package_root = shutil.copytree(POLICY_PACKAGE, tmp_path / "policy-package")
    resource = package_root / "resources" / "nested" / "limits.csv"
    resource.parent.mkdir(parents=True)
    resource.write_text("original\n", encoding="utf-8")
    graph = PolicyGraph.load(package_root)
    workspace = initialize_workspace(tmp_path, graph=graph)

    resource.write_text("changed\n", encoding="utf-8")
    loaded = ExecutionWorkspace.load(
        workspace.root,
        execution_id=workspace.execution_id,
        graph=PolicyGraph.load(package_root),
    )

    assert loaded.read_resource("nested/limits.csv").decode().splitlines() == [
        "original"
    ]


def test_ephemeral_upload_is_not_written_and_must_be_resupplied(
    tmp_path: Path,
) -> None:
    graph = PolicyGraph.load(POLICY_PACKAGE)
    request = RunRequest(
        "Review.",
        (
            RequestDocument(
                name="secret.txt",
                media_type="text/plain",
                value=b"unique-secret-bytes",
            ),
        ),
        False,
    )
    workspace = ExecutionWorkspace.initialize(
        execution_id="execution_001",
        graph=graph,
        request=request,
        workspace_store_root=tmp_path / "runtime",
    )

    assert not workspace.request_files_directory.exists()
    assert b"unique-secret-bytes" not in workspace.request_path.read_bytes()
    loaded = ExecutionWorkspace.load(
        workspace.root,
        execution_id=workspace.execution_id,
        graph=graph,
    )
    with pytest.raises(WorkspaceError, match="supplied again"):
        loaded.require_request_documents()
    restored = ExecutionWorkspace.load(
        workspace.root,
        execution_id=workspace.execution_id,
        graph=graph,
        request=request,
    )
    assert restored.read_request_document("files/secret.txt") == (
        b"unique-secret-bytes"
    )
