from pathlib import Path
from typing import Any

import pytest
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

import executor.hook as hooks_module
from executor.graph import PolicyGraph
from executor.hook import GraphHook, HookError, HookResult
from executor.request import RequestDocument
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
        graph=PolicyGraph.load(package),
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
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        node_hook_classes={
            "process": {"pre_node": "hooks/runtime_hooks.py:PreRunHook"}
        },
        hook_module=HOOK_MODULE,
    )
    execution = coordinator(
        workspace,
        ScriptedRunner({"process": [{"summary": "Done."}]}),
        monkeypatch,
    )

    with pytest.raises(HookError, match="concrete NodeHook subclass"):
        execution.run()


def test_hook_agent_receives_capabilities(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
        skill_names=["paystub-ocr"],
    )
    (workspace.resources_directory / "paystub.png").write_bytes(b"image-data")
    captured: dict[str, Any] = {}

    def employee_lookup(employee_id: str) -> str:
        return employee_id

    def factory(**kwargs: Any) -> RunnableLambda:
        captured.update(kwargs)

        def invoke(value: Any, config: dict[str, Any]) -> Any:
            captured["input"] = value
            captured["config"] = config
            return {
                "structured_response": {"summary": "Report prepared."}
            }

        return RunnableLambda(invoke)

    monkeypatch.setattr(
        hooks_module,
        "register_harness_profile",
        lambda *_: None,
    )
    monkeypatch.setattr(hooks_module, "create_deep_agent", factory)

    class AgentHook(GraphHook):
        def attempt(self) -> HookResult:
            return self.invoke_agent(
                "Prepare the report.",
                resource_paths=["paystub.png"],
                tools=[employee_lookup],
                skills=["paystub-ocr"],
            )

    hook = AgentHook(
        phase="post_run",
        workspace=workspace,
        attempt=1,
        model=FakeMessagesListChatModel(responses=[]),
        model_id="multimodal-hook-model",
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )

    assert hook.attempt().summary == "Report prepared."
    assert isinstance(captured["response_format"], ToolStrategy)
    assert captured["response_format"].schema is HookResult
    assert captured["tools"] == [employee_lookup]
    assert captured["skills"] == ["/skills"]
    skill_response = captured["backend"].download_files(
        ["/skills/paystub-ocr/SKILL.md"]
    )[0]
    assert skill_response.error is None
    assert b"name: paystub-ocr" in skill_response.content
    assert captured["input"]["messages"][0]["content"][1] == {
        "type": "image",
        "base64": "aW1hZ2UtZGF0YQ==",
        "mime_type": "image/png",
    }
    assert len(captured["input"]["messages"][0]["content"]) == 2


def test_hook_rejects_unsafe_resource_path(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    class AgentHook(GraphHook):
        def attempt(self) -> HookResult:
            return self.invoke_agent(
                "Read the attachment.",
                resource_paths=["../paystub.png"],
            )

    hook = AgentHook(
        phase="pre_run",
        workspace=workspace,
        attempt=1,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )

    with pytest.raises(ValueError):
        hook.attempt()


def test_hook_adds_request_tools_when_requested(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    document = RequestDocument(
        name="submission.png",
        media_type="image/png",
        value=b"image-data",
    )
    workspace.request_documents = (document,)
    workspace.request_record["documents"] = [document.metadata()]
    captured: dict[str, Any] = {}

    def factory(**kwargs: Any) -> RunnableLambda:
        captured.update(kwargs)
        return RunnableLambda(
            lambda *_: {"structured_response": {"summary": "Checked."}}
        )

    monkeypatch.setattr(hooks_module, "register_harness_profile", lambda *_: None)
    monkeypatch.setattr(hooks_module, "create_deep_agent", factory)

    class AgentHook(GraphHook):
        def attempt(self) -> HookResult:
            return self.invoke_agent("Inspect the request.", include_request=True)

    result = AgentHook(
        phase="pre_run",
        workspace=workspace,
        attempt=1,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    ).attempt()

    assert result.summary == "Checked."
    assert [tool.name for tool in captured["tools"]] == [
        "list_request_documents",
        "read_request_document",
    ]


@pytest.mark.parametrize(
    ("skill_name", "message"),
    [
        ("../outside", "Invalid hook skill name"),
        ("missing", "Hook skill does not exist"),
    ],
)
def test_hook_rejects_invalid_or_missing_skill_names(
    tmp_path: Path,
    skill_name: str,
    message: str,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    class AgentHook(GraphHook):
        def attempt(self) -> HookResult:
            return self.invoke_agent(
                "Use the requested skill.",
                skills=[skill_name],
            )

    hook = AgentHook(
        phase="pre_run",
        workspace=workspace,
        attempt=1,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )

    with pytest.raises(HookError, match=message):
        hook.attempt()
