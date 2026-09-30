"""HookExecutor orchestration around ExecutionCoordinator (src/executor/hook_executor.py).

Firing order, retries, resume skip logic, and dynamic hook-class loading.
Hook/GraphHook.invoke_agent() behavior itself lives in test_hook.py.
"""

from pathlib import Path

import pytest

from executor.graph import PolicyGraph
from executor.hook import HookError
from executor.workspace import ExecutionWorkspace
from tests.executor.runtime_helpers import (
    ScriptedRunner,
    control,
    coordinator,
    create_workspace,
    node,
)


HOOK_MODULE = '''
from executor.hook import GraphHook, HookResult


class PreRunHook(GraphHook):
    def attempt(self):
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        return HookResult(
            summary="Prepared memory.",
            memory=memory + "\\nPrepared by pre-run hook.\\n",
        )


class PostRunHook(GraphHook):
    def attempt(self):
        return HookResult(
            summary="Graph finished.",
        )
'''


def test_hooks_persist_results_and_update_memory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
            "post_run": "hooks/runtime_hooks.py:PostRunHook",
        },
        hook_module=HOOK_MODULE,
    )
    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )

    assert execution.run() == "completed"
    assert "Prepared by pre-run hook." in workspace.memory_path.read_text(
        encoding="utf-8"
    )
    assert [entry["phase"] for entry in workspace.history.hook_entries] == [
        "pre_run",
        "post_run",
    ]
    assert all(
        entry["status"] == "completed"
        for entry in workspace.history.hook_entries
    )
    assert workspace.history.hook_entries[-1]["result"]["summary"] == (
        "Graph finished."
    )


def test_hooks_and_tools_run_without_copies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
            "post_run": "hooks/runtime_hooks.py:PostRunHook",
        },
        hook_module=HOOK_MODULE,
        enable_copies=False,
    )

    assert workspace.enable_copies is False
    assert not (workspace.audit_directory / "hooks").exists()
    assert workspace.source_root == package.resolve()

    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )

    assert execution.run() == "completed"
    assert "Prepared by pre-run hook." in workspace.memory_path.read_text(
        encoding="utf-8"
    )
    assert workspace.history.hook_entries[-1]["result"]["summary"] == (
        "Graph finished."
    )


def test_failed_pre_run_hook_can_be_retried(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hook_module = '''
from executor.hook import GraphHook, HookResult


class PreRunHook(GraphHook):
    def attempt(self):
        if self.hook_attempt == 1:
            raise RuntimeError("not ready")
        return HookResult(summary="Ready.")
'''
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
        },
        hook_module=hook_module,
    )

    first = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )
    with pytest.raises(HookError, match="not ready"):
        first.run()
    assert workspace.history.entries == ()
    assert workspace.history.hook_entries[0]["status"] == "failed"

    second = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )
    assert second.resume() == "completed"
    assert [
        entry["attempt"] for entry in workspace.history.hook_entries
    ] == [1, 2]


def test_resume_skips_completed_hooks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
            "post_run": "hooks/runtime_hooks.py:PostRunHook",
        },
        hook_module=HOOK_MODULE,
    )
    coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    ).run()
    reloaded = ExecutionWorkspace.load(
        workspace.root,
        graph=PolicyGraph.load(package),
    )

    assert coordinator(
        reloaded,
        ScriptedRunner({}),
        monkeypatch,
    ).resume() == "completed"
    assert len(reloaded.history.hook_entries) == 2


def test_workspace_load_uses_audited_hook_after_source_changes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        hook_classes={
            "pre_run": "hooks/runtime_hooks.py:PreRunHook",
        },
        hook_module=HOOK_MODULE,
    )
    (package / "hooks" / "runtime_hooks.py").write_text(
        "changed = True\n",
        encoding="utf-8",
    )

    loaded = ExecutionWorkspace.load(
        workspace.root,
        graph=workspace.graph,
    )

    execution = coordinator(
        loaded,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )
    assert execution.run() == "completed"
    assert loaded.history.hook_entries[0]["result"]["summary"] == (
        "Prepared memory."
    )


NODE_HOOK_MODULE = '''
from executor.hook import NodeHook, HookResult


class PreNodeHook(NodeHook):
    def attempt(self):
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        return HookResult(
            summary=f"Prepared {self.node_id}.",
            memory=memory + f"\\nPrepared {self.node_id}.\\n",
        )


class PostNodeHook(NodeHook):
    def attempt(self):
        return HookResult(
            summary=(
                f"{self.node_id} attempt {self.node_attempt} said "
                f"{self.node_result['summary']}"
            ),
        )
'''


def test_node_hooks_run_around_their_node(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["first"],
        nodes={
            "first": node("process", next_nodes=["second"]),
            "second": node("process"),
        },
        node_hook_classes={
            "first": {
                "pre_node": "hooks/runtime_hooks.py:PreNodeHook",
                "post_node": "hooks/runtime_hooks.py:PostNodeHook",
            }
        },
        hook_module=NODE_HOOK_MODULE,
    )
    execution = coordinator(
        workspace,
        ScriptedRunner(
            {
                "first": [{"summary": "First done."}],
                "second": [{"summary": "Second done."}],
            }
        ),
        monkeypatch,
    )

    assert execution.run() == "completed"
    assert [
        (entry["phase"], entry["node_id"], entry["node_attempt"])
        for entry in workspace.history.hook_entries
    ] == [
        ("pre_node", "first", None),
        ("post_node", "first", 1),
    ]
    assert workspace.history.hook_entries[-1]["result"]["summary"] == (
        "first attempt 1 said First done."
    )
    assert "Prepared first." in workspace.memory_path.read_text(
        encoding="utf-8"
    )


def test_pre_node_hook_runs_once_across_node_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node("process", node_control=control(invalid="retry"))
        },
        node_hook_classes={
            "process": {"pre_node": "hooks/runtime_hooks.py:PreNodeHook"}
        },
        hook_module=NODE_HOOK_MODULE,
    )
    execution = coordinator(
        workspace,
        ScriptedRunner(
            {"process": [{"summary": ""}, {"summary": "Done."}]}
        ),
        monkeypatch,
    )

    assert execution.run() == "completed"
    assert len(workspace.history.entries) == 2
    assert len(workspace.history.hook_entries) == 1


def test_failed_post_node_hook_is_retried_on_resume(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hook_module = '''
from executor.hook import NodeHook, HookResult


class PostNodeHook(NodeHook):
    def attempt(self):
        if self.hook_attempt == 1:
            raise RuntimeError("not ready")
        return HookResult(summary="Reviewed.")
'''
    workspace, package = create_workspace(
        tmp_path,
        entries=["first"],
        nodes={
            "first": node("process", next_nodes=["second"]),
            "second": node("process"),
        },
        node_hook_classes={
            "first": {"post_node": "hooks/runtime_hooks.py:PostNodeHook"}
        },
        hook_module=hook_module,
    )
    script = {
        "first": [{"summary": "First done."}],
        "second": [{"summary": "Second done."}],
    }
    with pytest.raises(HookError, match="not ready"):
        coordinator(workspace, ScriptedRunner(script), monkeypatch).run()
    assert len(workspace.history.entries) == 1

    reloaded = ExecutionWorkspace.load(
        workspace.root,
        graph=PolicyGraph.load(package),
    )
    assert coordinator(
        reloaded,
        ScriptedRunner(script),
        monkeypatch,
    ).resume() == "completed"
    assert [
        entry["attempt"] for entry in reloaded.history.hook_entries
    ] == [1, 2]
    assert len(reloaded.history.entries) == 2


def test_node_hook_reference_rejects_graph_hook_class(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with pytest.raises(ValueError, match="concrete NodeHook subclass"):
        create_workspace(
            tmp_path,
            entries=["process"],
            nodes={"process": node("process")},
            node_hook_classes={
                "process": {"pre_node": "hooks/runtime_hooks.py:PreRunHook"}
            },
            hook_module=HOOK_MODULE,
        )
