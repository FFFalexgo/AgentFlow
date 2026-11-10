import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

import executor.workspace.workspace as workspace_module
from executor.graph import PolicyGraph
from executor.request import (
    RequestDocument,
    RunRequest,
)
from executor.workspace.workspace import ExecutionWorkspace, WorkspaceError
from tests.executor.runtime_helpers import node as synthetic_node, write_package

NODE_ID = "process_a"
EXECUTION_ID = "exec_20260809_120000"

HOOK_MODULE = '''
from executor.hook import GraphHook, HookResult


class PreRunHook(GraphHook):
    def attempt(self):
        return HookResult(summary="ok")
'''

TOOLS_MODULE = '''
from langchain_core.tools import tool


@tool("noop")
def noop() -> str:
    """Do nothing."""

    return "ok"
'''


@pytest.fixture(autouse=True)
def fixed_execution_id(monkeypatch: pytest.MonkeyPatch) -> None:
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz: timezone | None = None) -> "FixedDatetime":
            assert tz is timezone.utc
            return cls(2026, 8, 9, 12, 0, 0, tzinfo=timezone.utc)

    monkeypatch.setattr(
        workspace_module,
        "datetime",
        FixedDatetime,
    )


def default_package(tmp_path: Path, **overrides: object) -> Path:
    """Write a throwaway package with one node, a hook, and a tool."""

    arguments = {
        "entries": [NODE_ID],
        "nodes": {NODE_ID: synthetic_node("process")},
        "hook_classes": {"pre_run": "hooks/runtime_hooks.py:PreRunHook"},
        "hook_module": HOOK_MODULE,
        "node_local_tools": {NODE_ID: ["tools/runtime_tools.py:noop"]},
        "tools_module": TOOLS_MODULE,
        **overrides,
    }
    return write_package(tmp_path, **arguments)


def default_graph(tmp_path: Path, **overrides: object) -> PolicyGraph:
    return PolicyGraph.load(default_package(tmp_path, **overrides))


def create_inputs(tmp_path: Path, name: str = "source-inputs") -> Path:
    inputs = tmp_path / name
    inputs.mkdir()
    (inputs / "case.md").write_text("# Case\n", encoding="utf-8")
    return inputs


def create_request(inputs: Path, *, copy_user_docs: bool = True) -> RunRequest:
    return RunRequest(
        text="Review this case.",
        documents=(
            RequestDocument(
                name="case.md",
                media_type="text/markdown",
                value=inputs / "case.md",
            ),
        ),
        copy_user_docs=copy_user_docs,
    )


def initialize_workspace(
    tmp_path: Path,
    *,
    graph: PolicyGraph | None = None,
    inputs: Path | None = None,
    copy_graph_files: bool = True,
) -> ExecutionWorkspace:
    resolved_graph = graph or default_graph(tmp_path)
    return ExecutionWorkspace.initialize(
        workspace_store_root=tmp_path / "runtime",
        request=create_request(inputs or create_inputs(tmp_path)),
        graph=resolved_graph,
        copy_graph_files=copy_graph_files,
    )


def test_initialize_returns_complete_execution_aggregate(tmp_path: Path) -> None:
    graph = default_graph(tmp_path)
    inputs = create_inputs(tmp_path)
    before = datetime.now(timezone.utc)
    workspace = ExecutionWorkspace.initialize(
        workspace_store_root=str(tmp_path / "runtime"),
        request=create_request(inputs),
        graph=graph,
        copy_graph_files=True,
    )
    after = datetime.now(timezone.utc)

    assert workspace.execution_id == EXECUTION_ID
    assert workspace.graph is graph
    assert workspace.history.graph is graph
    assert workspace.root == (
        tmp_path / "runtime" / graph.policy_id / EXECUTION_ID
    )
    assert workspace.history.path == workspace.history_path
    assert workspace.agents_directory.is_dir()
    assert workspace.executor_prompt_path.is_file()
    assert workspace.audit_directory == workspace.root / "audit"
    assert workspace.raw_checkpoints_path == (
        workspace.audit_directory / "langgraph-checkpoints.sqlite"
    )
    assert workspace.skills == {}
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
    assert (audit_directory / "source-memory-template.json").read_bytes() == (
        template
    )
    assert json.loads(workspace.memory_path.read_bytes()) == json.loads(
        template.replace(b"<execution_id>", EXECUTION_ID.encode())
    )
    assert {path.name for path in audit_directory.iterdir()} == {
        "source-graph.json",
        "source-memory-template.json",
        "source-overlay.json",
        "hooks",
        "tools",
    }


def test_manifest_records_local_and_mcp_tools_mentioned_in_overlay(tmp_path: Path) -> None:
    graph = default_graph(
        tmp_path, node_mcp_tools={NODE_ID: ["paystub:compute_net_pay", "calc:add"]}
    )
    workspace = ExecutionWorkspace.initialize(
        workspace_store_root=tmp_path / "runtime",
        request=create_request(create_inputs(tmp_path), copy_user_docs=False),
        graph=graph,
    )

    sources = json.loads(workspace.manifest_path.read_text(encoding="utf-8"))["sources"]
    assert sources["local_tools"] == ["tools/runtime_tools.py:noop"]
    assert sources["mcp_tools"] == ["paystub:compute_net_pay", "calc:add"]
    # Only local tool sources are copied; an MCP tool has no package file.
    assert not (workspace.audit_directory / "paystub").exists()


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
    graph = default_graph(tmp_path)
    workspace = ExecutionWorkspace.initialize(
        request=create_request(create_inputs(tmp_path)),
        graph=graph,
        copy_graph_files=True,
    )

    assert workspace.root == (
        default_store / graph.policy_id / EXECUTION_ID
    )


def test_workspace_preserves_optional_overlay_as_audit_only_source(
    tmp_path: Path,
) -> None:
    graph = default_graph(tmp_path)
    workspace = initialize_workspace(tmp_path, graph=graph)

    audit_overlay_path = workspace.root / "audit" / "source-overlay.json"
    assert audit_overlay_path.read_bytes() == (
        graph.overlay_path.read_bytes()
    )
    assert not (workspace.root / "overlay.json").exists()
    loaded = ExecutionWorkspace.load(
        workspace.root,
        graph=graph,
    )
    assert loaded.graph is graph


def test_workspace_initialization_does_not_modify_sources(tmp_path: Path) -> None:
    graph = default_graph(tmp_path)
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
        workspace_store_root=tmp_path / "runtime",
        request=create_request(inputs),
        graph=graph,
        copy_graph_files=True,
    )
    assert {path: path.read_bytes() for path in source_before} == source_before


@pytest.mark.parametrize("complete", [False, True])
def test_existing_workspace_is_not_overwritten(
    tmp_path: Path,
    complete: bool,
) -> None:
    graph = default_graph(tmp_path)
    inputs = create_inputs(tmp_path)
    workspace_root = tmp_path / "runtime" / graph.policy_id / EXECUTION_ID
    if complete:
        ExecutionWorkspace.initialize(
            workspace_store_root=tmp_path / "runtime",
            request=create_request(inputs),
            graph=graph,
            copy_graph_files=True,
        )
    else:
        workspace_root.mkdir(parents=True)
        (workspace_root / "diagnostic.txt").write_text(
            "Retain me.\n",
            encoding="utf-8",
        )

    with pytest.raises(WorkspaceError, match="already exists"):
        ExecutionWorkspace.initialize(
            workspace_store_root=tmp_path / "runtime",
            request=create_request(inputs),
            graph=graph,
            copy_graph_files=True,
        )
    if not complete:
        assert (workspace_root / "diagnostic.txt").is_file()

def test_failed_initialization_retains_exact_incomplete_workspace(
    tmp_path: Path,
) -> None:
    package_root = default_package(tmp_path)
    # No <execution_id> placeholder, so initialization must fail.
    (package_root / "memory.json").write_text(
        '{"metadata": {"execution_id": "fixed", "graph_id": "g"}}\n',
        encoding="utf-8",
    )
    graph = PolicyGraph.load(package_root)
    inputs = create_inputs(tmp_path)
    expected_root = tmp_path / "runtime" / graph.policy_id / EXECUTION_ID

    with pytest.raises(WorkspaceError) as raised:
        ExecutionWorkspace.initialize(
            workspace_store_root=tmp_path / "runtime",
            request=create_request(inputs),
            graph=graph,
            copy_graph_files=True,
        )
    assert str(expected_root) in str(raised.value)
    assert expected_root.is_dir()
    assert not (expected_root / ".complete").exists()
    assert (expected_root / "audit" / "source-graph.json").is_file()


def test_history_failure_leaves_workspace_without_complete_marker(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = default_graph(tmp_path)
    inputs = create_inputs(tmp_path)
    expected_root = tmp_path / "runtime" / graph.policy_id / EXECUTION_ID

    def fail_history(*_: object, **__: object) -> None:
        raise RuntimeError("simulated history failure")

    monkeypatch.setattr(
        workspace_module.HistorySession,
        "initialize",
        fail_history,
    )
    with pytest.raises(RuntimeError, match="simulated history failure"):
        ExecutionWorkspace.initialize(
            workspace_store_root=tmp_path / "runtime",
            request=create_request(inputs),
            graph=graph,
            copy_graph_files=True,
        )
    assert expected_root.is_dir()
    assert not (expected_root / ".complete").exists()


def test_workspace_creation_uses_no_staging_directory(tmp_path: Path) -> None:
    workspace = initialize_workspace(tmp_path)
    policy_root = workspace.root.parent
    assert [path.name for path in policy_root.iterdir()] == [EXECUTION_ID]


def test_load_reconstructs_workspace_with_supplied_graph(tmp_path: Path) -> None:
    initialized = initialize_workspace(tmp_path)
    loaded = ExecutionWorkspace.load(
        initialized.root,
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
            graph=workspace.graph,
        )


def test_load_accepts_semantically_identical_graph_source(
    tmp_path: Path,
) -> None:
    initialized = initialize_workspace(tmp_path / "first")
    second_package = default_package(tmp_path / "second")
    with (second_package / "graph.json").open("a", encoding="utf-8") as graph_file:
        graph_file.write("\n")
    second_graph = PolicyGraph.load(second_package)

    loaded = ExecutionWorkspace.load(
        initialized.root,
        graph=second_graph,
    )

    assert loaded.graph.graph_hash == initialized.graph.graph_hash


def test_load_rejects_missing_file_even_with_complete_marker(
    tmp_path: Path,
) -> None:
    workspace = initialize_workspace(tmp_path)
    workspace.memory_path.unlink()
    with pytest.raises(WorkspaceError, match="paths are missing"):
        ExecutionWorkspace.load(
            workspace.root,
            graph=workspace.graph,
        )


def test_initialize_and_load_cache_policy_package_skills(
    tmp_path: Path,
) -> None:
    package = default_package(tmp_path, skill_names=["required"])
    skill = package / "skills" / "required"
    graph = PolicyGraph.load(package)
    workspace = ExecutionWorkspace.initialize(
        workspace_store_root=tmp_path / "runtime",
        request=create_request(create_inputs(tmp_path)),
        graph=graph,
        copy_graph_files=True,
    )

    loaded = ExecutionWorkspace.load(
        workspace.root,
        graph=graph,
    )

    assert workspace.skills == {"required": skill.resolve()}
    assert loaded.skills == workspace.skills
    assert not (loaded.root / "skills").exists()


def test_invalid_skill_fails_before_workspace_creation(tmp_path: Path) -> None:
    package = default_package(tmp_path)
    (package / "skills" / "invalid").mkdir(parents=True)
    graph = PolicyGraph.load(package)
    runtime = tmp_path / "runtime"

    with pytest.raises(WorkspaceError, match="missing a valid SKILL.md"):
        ExecutionWorkspace.initialize(
            workspace_store_root=runtime,
            request=create_request(create_inputs(tmp_path)),
            graph=graph,
            copy_graph_files=True,
        )

    assert not runtime.exists()


def test_resources_are_copied_once_and_loaded_from_workspace(
    tmp_path: Path,
) -> None:
    package_root = default_package(tmp_path)
    resource = package_root / "resources" / "nested" / "limits.csv"
    resource.parent.mkdir(parents=True)
    resource.write_text("original\n", encoding="utf-8")
    graph = PolicyGraph.load(package_root)
    workspace = initialize_workspace(tmp_path, graph=graph)

    resource.write_text("changed\n", encoding="utf-8")
    loaded = ExecutionWorkspace.load(
        workspace.root,
        graph=PolicyGraph.load(package_root),
    )

    assert loaded.read_resource("nested/limits.csv").decode().splitlines() == [
        "original"
    ]


def test_workspace_retains_uploads_when_requested(
    tmp_path: Path,
) -> None:
    graph = default_graph(tmp_path)
    request = RunRequest(
        "Review.",
        (
            RequestDocument(
                name="secret.txt",
                media_type="text/plain",
                value=b"unique-secret-bytes",
            ),
        ),
        copy_user_docs=True,
    )
    workspace = ExecutionWorkspace.initialize(
        graph=graph,
        request=request,
        workspace_store_root=tmp_path / "runtime",
        copy_graph_files=True,
    )

    assert workspace.request_files_directory.joinpath("secret.txt").read_bytes() == (
        b"unique-secret-bytes"
    )
    assert workspace.request_record["copy_user_docs"] is True
    loaded = ExecutionWorkspace.load(
        workspace.root,
        graph=graph,
    )
    document = loaded.request_documents[0]
    assert document.reference == "files/secret.txt"
    assert document.read(0, document.size) == b"unique-secret-bytes"


def test_default_workspace_does_not_retain_uploads(
    tmp_path: Path,
) -> None:
    graph = default_graph(tmp_path)
    request = RunRequest(
        "Review.",
        (
            RequestDocument(
                name="secret.txt",
                media_type="text/plain",
                value=b"unique-secret-bytes",
            ),
        ),
    )
    workspace = ExecutionWorkspace.initialize(
        graph=graph,
        request=request,
        workspace_store_root=tmp_path / "runtime",
        copy_graph_files=True,
    )

    assert not workspace.request_files_directory.exists()
    assert workspace.request_record["copy_user_docs"] is False
    assert workspace.request_documents[0].value == b"unique-secret-bytes"
    request_record = json.loads(
        workspace.request_path.read_text(encoding="utf-8")
    )
    assert request_record["copy_user_docs"] is False
    assert "path" not in request_record["documents"][0]
    assert "source_path" not in request_record["documents"][0]


def test_copy_user_docs_without_copy_graph_files_still_creates_request_files(
    tmp_path: Path,
) -> None:
    package_root = default_package(tmp_path)
    graph = PolicyGraph.load(package_root)
    inputs = create_inputs(tmp_path)
    request = RunRequest(
        text="Review this case.",
        documents=(
            RequestDocument(
                name="case.md",
                media_type="text/markdown",
                value=inputs / "case.md",
            ),
        ),
        copy_user_docs=True,
    )

    workspace = ExecutionWorkspace.initialize(
        workspace_store_root=tmp_path / "runtime",
        request=request,
        graph=graph,
        copy_graph_files=False,
    )

    assert workspace.copy_graph_files is False
    assert not workspace.agents_directory.exists()
    assert not workspace.resources_directory.exists()
    assert workspace.request_files_directory.joinpath("case.md").is_file()
    assert workspace.request_record["copy_user_docs"] is True

    loaded = ExecutionWorkspace.load(workspace.root, graph=graph)
    assert loaded.copy_graph_files is False
    document = loaded.request_documents[0]
    assert document.reference == "files/case.md"
    assert document.read(0, document.size) == (inputs / "case.md").read_bytes()


def test_copy_user_docs_without_copy_graph_files_accepts_in_memory_documents(
    tmp_path: Path,
) -> None:
    graph = default_graph(tmp_path)
    request = RunRequest(
        text="Review.",
        documents=(
            RequestDocument(
                name="secret.txt",
                media_type="text/plain",
                value=b"unique-secret-bytes",
            ),
        ),
        copy_user_docs=True,
    )

    workspace = ExecutionWorkspace.initialize(
        workspace_store_root=tmp_path / "runtime",
        request=request,
        graph=graph,
        copy_graph_files=False,
    )

    assert workspace.request_files_directory.joinpath("secret.txt").read_bytes() == (
        b"unique-secret-bytes"
    )


def test_initialize_without_copies_references_original_sources(
    tmp_path: Path,
) -> None:
    package_root = default_package(tmp_path)
    resource = package_root / "resources" / "nested" / "limits.csv"
    resource.parent.mkdir(parents=True)
    resource.write_text("original\n", encoding="utf-8")
    graph = PolicyGraph.load(package_root)
    inputs = create_inputs(tmp_path)
    workspace = ExecutionWorkspace.initialize(
        workspace_store_root=tmp_path / "runtime",
        request=create_request(inputs, copy_user_docs=False),
        graph=graph,
        copy_graph_files=False,
    )

    assert workspace.copy_graph_files is False
    assert not workspace.agents_directory.exists()
    assert not workspace.resources_directory.exists()
    assert not workspace.request_directory.exists()
    assert not (workspace.audit_directory / "hooks").exists()
    assert not (workspace.audit_directory / "tools").exists()
    assert not (workspace.audit_directory / "source-graph.json").exists()

    # The executor prompt and hook/tool sources resolve from the packaged
    # locations instead of copies.
    assert workspace.executor_prompt_path.is_file()
    assert workspace.source_root == graph.package_root

    assert workspace.list_resources() == [
        {"path": "case.txt", "size": (package_root / "resources" / "case.txt").stat().st_size},
        {"path": "nested/limits.csv", "size": resource.stat().st_size},
    ]
    assert workspace.read_resource("nested/limits.csv") == resource.read_bytes()

    request_record = json.loads(workspace.manifest_path.read_text(encoding="utf-8"))["request"]
    assert request_record["copy_user_docs"] is False
    assert request_record["documents"][0]["source_path"] == str(
        inputs / "case.md"
    )

    # Editing the source after initialization is immediately visible, since
    # nothing was copied.
    resource.write_text("changed\n", encoding="utf-8")
    assert workspace.read_resource("nested/limits.csv") == resource.read_bytes()


def test_initialize_without_copies_rejects_in_memory_documents(
    tmp_path: Path,
) -> None:
    graph = default_graph(tmp_path)
    request = RunRequest(
        text="Review.",
        documents=(
            RequestDocument(
                name="secret.txt",
                media_type="text/plain",
                value=b"in-memory-bytes",
            ),
        ),
    )

    with pytest.raises(WorkspaceError, match="path-backed"):
        ExecutionWorkspace.initialize(
            workspace_store_root=tmp_path / "runtime",
            request=request,
            graph=graph,
            copy_graph_files=False,
        )


def test_load_without_copies_reconstructs_from_manifest_and_source_paths(
    tmp_path: Path,
) -> None:
    package_root = default_package(tmp_path)
    resource = package_root / "resources" / "limits.csv"
    resource.write_text("original\n", encoding="utf-8")
    graph = PolicyGraph.load(package_root)
    inputs = create_inputs(tmp_path)
    workspace = ExecutionWorkspace.initialize(
        workspace_store_root=tmp_path / "runtime",
        request=create_request(inputs, copy_user_docs=False),
        graph=graph,
        copy_graph_files=False,
    )

    loaded = ExecutionWorkspace.load(workspace.root, graph=graph)

    assert loaded.copy_graph_files is False
    assert loaded.request_documents[0].value == inputs / "case.md"
    assert loaded.read_resource("limits.csv") == resource.read_bytes()
    assert loaded.source_root == graph.package_root
