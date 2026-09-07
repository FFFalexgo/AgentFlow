from pathlib import Path
from typing import Any

import pytest
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

import executor.hooks as hooks_module
from executor.graph import PolicyGraph
from executor.hooks import Hook, HookError, HookResult
from executor.request import RequestDocument
from executor.workspace import ExecutionWorkspace
from tests.executor.runtime_helpers import (
    ScriptedRunner,
    coordinator,
    create_workspace,
    node,
)


HOOK_MODULE = '''
from executor.hooks import Hook, HookResult


class PreRunHook(Hook):
    def attempt(self):
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        return HookResult(
            summary="Prepared memory.",
            memory=memory + "\\nPrepared by pre-run hook.\\n",
        )


class PostRunHook(Hook):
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
    assert [entry["node_id"] for entry in workspace.history.hook_entries] == [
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
from executor.hooks import Hook, HookResult


class PreRunHook(Hook):
    def attempt(self):
        if self.attempt_number == 1:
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

    class AgentHook(Hook):
        def attempt(self) -> HookResult:
            return self.invoke_agent(
                "Prepare the report.",
                resources=["paystub.png"],
                tools=[employee_lookup],
                skills=["paystub-ocr"],
            )

    hook = AgentHook(
        node_id="post_run",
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

    class AgentHook(Hook):
        def attempt(self) -> HookResult:
            return self.invoke_agent(
                "Read the attachment.",
                resources=["../paystub.png"],
            )

    hook = AgentHook(
        node_id="pre_run",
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

    class AgentHook(Hook):
        def attempt(self) -> HookResult:
            return self.invoke_agent("Inspect the request.", include_request=True)

    result = AgentHook(
        node_id="pre_run",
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

    class AgentHook(Hook):
        def attempt(self) -> HookResult:
            return self.invoke_agent(
                "Use the requested skill.",
                skills=[skill_name],
            )

    hook = AgentHook(
        node_id="pre_run",
        workspace=workspace,
        attempt=1,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )

    with pytest.raises(HookError, match=message):
        hook.attempt()
