from pathlib import Path

import pytest

from executor.graph import PolicyGraph
from executor.workspace import ExecutionWorkspace
from tests.executor.runtime_helpers import (
    ScriptedRunner,
    control,
    coordinator,
    create_workspace,
    node,
)


def test_resume_records_interrupted_attempt_once_then_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={
            "process": node(
                "process",
                node_control=control(error="retry", max_attempts=2),
            )
        },
    )
    interrupted = ScriptedRunner({"process": [KeyboardInterrupt()]})
    execution = coordinator(workspace, interrupted, monkeypatch)
    with pytest.raises(KeyboardInterrupt):
        execution.run()
    assert workspace.history.entries == ()

    graph = PolicyGraph.load(package)
    reloaded = ExecutionWorkspace.load(
        workspace.root,
        execution_id=workspace.execution_id,
        graph=graph,
    )
    retry = ScriptedRunner({"process": [{"summary": "Recovered."}]})
    resumed = coordinator(
        reloaded,
        retry,
        monkeypatch,
        has_checkpoint=True,
    )
    state = resumed.resume()

    assert state == "completed"
    assert retry.calls == [("process", 2)]
    assert [entry["attempt"] for entry in reloaded.history.entries] == [1, 2]
    assert reloaded.history.entries[0]["errors"][0]["code"] == "interrupted"
    assert reloaded.history.entries[1]["status"] == "completed"

    again = ExecutionWorkspace.load(
        workspace.root,
        execution_id=workspace.execution_id,
        graph=PolicyGraph.load(package),
    )
    final_state = coordinator(
        again,
        ScriptedRunner({}),
        monkeypatch,
    ).resume()
    assert final_state == "completed"
    assert len(again.history.entries) == 2


def test_resume_reruns_same_attempt_when_no_checkpoint_exists(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    interrupted = coordinator(
        workspace,
        ScriptedRunner({"process": [KeyboardInterrupt()]}),
        monkeypatch,
    )
    with pytest.raises(KeyboardInterrupt):
        interrupted.run()

    reloaded = ExecutionWorkspace.load(
        workspace.root,
        execution_id=workspace.execution_id,
        graph=PolicyGraph.load(package),
    )
    retry = ScriptedRunner({"process": [{"summary": "Recovered."}]})
    state = coordinator(reloaded, retry, monkeypatch).resume()

    assert state == "completed"
    assert retry.calls == [("process", 1)]
    assert [entry["attempt"] for entry in reloaded.history.entries] == [1]


def test_resume_does_not_duplicate_history_finalized_before_checkpoint(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, package = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    original_append = workspace.history.append

    def append_then_interrupt(entry: dict) -> None:
        original_append(entry)
        raise KeyboardInterrupt()

    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )
    with monkeypatch.context() as patch:
        patch.setattr(
            type(workspace.history),
            "append",
            lambda self, entry: append_then_interrupt(entry),
        )
        with pytest.raises(KeyboardInterrupt):
            execution.run()
    assert len(workspace.history.entries) == 1

    reloaded = ExecutionWorkspace.load(
        workspace.root,
        execution_id=workspace.execution_id,
        graph=PolicyGraph.load(package),
    )
    state = coordinator(
        reloaded,
        ScriptedRunner({}),
        monkeypatch,
    ).resume()
    assert state == "completed"
    assert len(reloaded.history.entries) == 1
