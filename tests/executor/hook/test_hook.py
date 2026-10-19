"""Hook and GraphHook base behavior (src/executor/hook/hook.py).

Exercises invoke_agent() directly on a hand-built hook instance; HookExecutor
orchestration (firing order, retries, resume) lives in test_hook_executor.py.
"""

from pathlib import Path
from typing import Any

import pytest
from langchain.agents.middleware.types import AgentState
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph

import executor.hook.hook as hooks_module
from executor.middleware.document import DocumentMiddleware
from executor.hook import GraphHook, HookError, HookResult
from executor.request import RequestDocument
from tests.executor.runtime_helpers import create_workspace, node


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

    @tool
    def employee_lookup(employee_id: str) -> str:
        """Look up an employee by identifier."""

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


def test_hook_rejects_non_tool_capabilities(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    def employee_lookup(employee_id: str) -> str:
        return employee_id

    class AgentHook(GraphHook):
        def attempt(self) -> HookResult:
            return self.invoke_agent(
                "Prepare the report.",
                tools=[employee_lookup],  # type: ignore[list-item]
            )

    hook = AgentHook(
        phase="post_run",
        workspace=workspace,
        attempt=1,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )

    with pytest.raises(HookError, match="must be BaseTool instances"):
        hook.attempt()


def test_hook_recovers_raw_messages_after_invocation_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An exception raised mid-invocation (e.g. a recursion-limit failure)
    still leaves the last checkpointed messages recoverable."""

    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    def echo(state: dict[str, Any]) -> dict[str, Any]:
        return {
            "messages": [
                {"role": "assistant", "content": "recorded before failure"}
            ]
        }

    def boom(state: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("simulated invocation failure")

    def factory(*, checkpointer: Any, **_: Any) -> Any:
        graph = StateGraph(AgentState)
        graph.add_node("echo", echo)
        graph.add_node("boom", boom)
        graph.add_edge(START, "echo")
        graph.add_edge("echo", "boom")
        return graph.compile(checkpointer=checkpointer)

    monkeypatch.setattr(hooks_module, "register_harness_profile", lambda *_: None)
    monkeypatch.setattr(hooks_module, "create_deep_agent", factory)

    class AgentHook(GraphHook):
        def attempt(self) -> HookResult:
            return self.invoke_agent("Prepare the report.")

    hook = AgentHook(
        phase="post_run",
        workspace=workspace,
        attempt=1,
        model=FakeMessagesListChatModel(responses=[]),
        profile_key="test-provider:test-model",
        checkpointer=InMemorySaver(),
    )

    with pytest.raises(RuntimeError, match="simulated invocation failure"):
        hook.attempt()

    assert hook.agent_invoked
    assert hook.raw_messages
    assert hook.raw_messages[-1].content == "recorded before failure"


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
    assert captured["tools"] == []
    document_middleware = captured["middleware"][-1]
    assert isinstance(document_middleware, DocumentMiddleware)
    assert [tool.name for tool in document_middleware.tools] == [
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
