"""Hook and GraphHook base behavior (src/executor/hook/hook.py).

Exercises invoke_agent() directly on a hand-built hook instance; HookExecutor
orchestration (firing order, retries, resume) lives in test_hook_executor.py.
"""

from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from langchain.agents.middleware.types import AgentState
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models.fake_chat_models import (
    FakeMessagesListChatModel,
)
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import START, StateGraph
from pydantic import BaseModel, ValidationError

import executor.hook.hook as hooks_module
from executor.middleware.document import DocumentMiddleware
from executor.hook import GraphHook, HookError, HookResult
from executor.request import RequestDocument
from executor.types import ExecutorType
from provider import ProviderSession
from tests.executor.runtime_helpers import create_workspace, node
from tests.session_helpers import model_session


@pytest.fixture
def session(monkeypatch: pytest.MonkeyPatch) -> Generator[ProviderSession, None, None]:
    with model_session(monkeypatch, FakeMessagesListChatModel(responses=[])) as opened:
        yield opened


def test_hook_agent_receives_capabilities(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    session: ProviderSession,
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
        checkpointer=InMemorySaver(),
        provider_session=session,
    )

    assert hook.attempt().summary == "Report prepared."
    assert hook.agent_record["model_id"] == "fake-model"
    assert captured["model"] is hook._handle.model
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


@pytest.mark.parametrize("model_profile,expected", [(None, "hook"), ("executor", "executor")])
def test_hook_agent_uses_the_selected_model_profile(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    model_profile: str | None,
    expected: str,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )
    models = {
        "executor": FakeMessagesListChatModel(responses=[]),
        "hook": FakeMessagesListChatModel(responses=[]),
    }
    captured: dict[str, Any] = {}

    def factory(**kwargs: Any) -> RunnableLambda:
        captured.update(kwargs)
        return RunnableLambda(lambda value, config: {"structured_response": {"summary": "Done."}})

    monkeypatch.setattr(hooks_module, "register_harness_profile", lambda *_: None)
    monkeypatch.setattr(hooks_module, "create_deep_agent", factory)

    class AgentHook(GraphHook):
        def attempt(self) -> HookResult:
            options = {} if model_profile is None else {"model_profile": model_profile}
            return self.invoke_agent("Prepare the report.", **options)

    with model_session(monkeypatch, models=models) as session:
        hook = AgentHook(
            phase="post_run", workspace=workspace, attempt=1,
            checkpointer=InMemorySaver(), provider_session=session,
        )
        hook.attempt()

    assert captured["model"] is models[expected]
    assert hook.agent_record["profile"] == expected


class _ToolCallModel:
    """Fake chat model returning one canned tool call (or none) per invoke()."""

    def __init__(self, responses: list[dict | None]) -> None:
        self._responses = list(responses)
        self.calls = 0
        self.callbacks = None
        self.tool_choice = None
        self.tool_spec = None

    def bind_tools(self, tools: list[dict], *, tool_choice: str) -> "_ToolCallModel":
        self.tool_spec = tools[0]
        self.tool_choice = tool_choice
        return self

    def invoke(self, messages: list[Any]) -> AIMessage:
        self.calls += 1
        args = self._responses[min(self.calls, len(self._responses)) - 1]
        calls = [] if args is None else [{"name": "record", "args": args, "id": "t1"}]
        return AIMessage(content="", tool_calls=calls)


def _direct_hook(workspace: Any, session: Any) -> GraphHook:
    class DirectHook(GraphHook):
        def attempt(self) -> HookResult:
            return HookResult(summary="Done.")

    return DirectHook(phase="post_run", workspace=workspace, attempt=1, provider_session=session)


class _Record(BaseModel):
    """Record the value."""

    a: str


def test_hook_base_model_forces_the_tool_and_records_the_handle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path, entries=["process"], nodes={"process": node("process")},
    )
    model = _ToolCallModel([{"a": "1"}])

    with model_session(monkeypatch, models={"hook": model}) as session:
        hook = _direct_hook(workspace, session)
        result = hook.invoke_base_model(
            [HumanMessage(content="Extract.")], _Record,
        )
        assert result == _Record(a="1")
        assert model.tool_choice == "_Record"
        assert model.tool_spec["function"]["description"] == "Record the value."
        assert model.tool_spec["function"]["parameters"] == _Record.model_json_schema()
        assert hook.agent_invoked
        assert hook.agent_record["profile"] == "hook"
        with pytest.raises(HookError, match="only once"):
            hook.invoke_base_model([], _Record)


def test_hook_base_model_retries_then_validates_with_the_last_attempt_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path, entries=["process"], nodes={"process": node("process")},
    )
    model = _ToolCallModel([None, {"a": 1}, {"a": "1"}])
    sleeps: list[float] = []
    monkeypatch.setattr(hooks_module.time, "sleep", sleeps.append)
    seen: list[bool] = []

    def validate(result: _Record, is_last: bool) -> dict:
        seen.append(is_last)
        return {**result.model_dump(), "checked": True}

    with model_session(monkeypatch, models={"hook": model}) as session:
        result = _direct_hook(workspace, session).invoke_base_model(
            [], _Record, max_attempts=3, validate=validate,
        )

    assert result == {"a": "1", "checked": True}
    assert model.calls == 3
    assert sleeps == [1, 2]
    assert seen == [True]


def test_hook_base_model_fails_after_max_attempts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, _ = create_workspace(
        tmp_path, entries=["process"], nodes={"process": node("process")},
    )
    model = _ToolCallModel([None])
    monkeypatch.setattr(hooks_module.time, "sleep", lambda seconds: None)

    with model_session(monkeypatch, models={"hook": model}) as session:
        with pytest.raises(HookError, match="failed after 2 attempts"):
            _direct_hook(workspace, session).invoke_base_model(
                [], _Record, max_attempts=2,
            )
    assert model.calls == 2


def test_hook_base_model_requires_provider_session(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path, entries=["process"], nodes={"process": node("process")},
    )

    with pytest.raises(HookError, match="not configured"):
        _direct_hook(workspace, None).invoke_base_model([], _Record)


def test_hook_base_model_failed_resolve_does_not_mark_the_agent_invoked(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path, entries=["process"], nodes={"process": node("process")},
    )

    class BrokenSession:
        def resolve(self, selection: Any, *, scope: str) -> Any:
            raise RuntimeError("no such profile")

    hook = _direct_hook(workspace, BrokenSession())
    with pytest.raises(RuntimeError, match="no such profile"):
        hook.invoke_base_model([], _Record)
    assert not hook.agent_invoked


@pytest.mark.parametrize("agent_type,message", [
    (ExecutorType.no_llm, "no_llm is not allowed"),
    (ExecutorType.reactagent, "not implemented: reactagent"),
])
def test_hook_agent_rejects_unavailable_agent_types(
    tmp_path: Path, session: ProviderSession, agent_type: ExecutorType, message: str,
) -> None:
    workspace, _ = create_workspace(
        tmp_path, entries=["process"], nodes={"process": node("process")},
    )
    hook = _direct_hook(workspace, session)
    hook.checkpointer = InMemorySaver()

    with pytest.raises(HookError, match=message):
        hook.invoke_agent("Prepare the report.", agent_type=agent_type)
    assert not hook.agent_invoked


def test_hook_rejects_an_empty_model_profile(tmp_path: Path, session: ProviderSession) -> None:
    workspace, _ = create_workspace(
        tmp_path, entries=["process"], nodes={"process": node("process")},
    )

    class AgentHook(GraphHook):
        def attempt(self) -> HookResult:
            return self.invoke_agent("Prepare the report.", model_profile=" ")

    hook = AgentHook(
        phase="post_run", workspace=workspace, attempt=1,
        checkpointer=InMemorySaver(), provider_session=session,
    )
    with pytest.raises(HookError, match="model_profile"):
        hook.attempt()
    assert hook.agent_record is None


def test_hook_requires_provider_session_and_checkpointer(tmp_path: Path) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["process"],
        nodes={"process": node("process")},
    )

    class AgentHook(GraphHook):
        def attempt(self) -> HookResult:
            return self.invoke_agent("Prepare the report.")

    hook = AgentHook(phase="post_run", workspace=workspace, attempt=1)

    with pytest.raises(HookError, match="resources are not configured"):
        hook.attempt()
    assert hook.agent_record is None
    assert hook.current_usage is None


def test_hook_rejects_non_tool_capabilities(
    tmp_path: Path, session: ProviderSession
) -> None:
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
        checkpointer=InMemorySaver(),
        provider_session=session,
    )

    with pytest.raises(HookError, match="must be BaseTool instances"):
        hook.attempt()


def test_hook_recovers_raw_messages_after_invocation_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    session: ProviderSession,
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
        checkpointer=InMemorySaver(),
        provider_session=session,
    )

    with pytest.raises(RuntimeError, match="simulated invocation failure"):
        hook.attempt()

    assert hook.agent_invoked
    assert hook.raw_messages
    assert hook.raw_messages[-1].content == "recorded before failure"


def test_hook_rejects_unsafe_resource_path(
    tmp_path: Path, session: ProviderSession
) -> None:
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
        checkpointer=InMemorySaver(),
        provider_session=session,
    )

    with pytest.raises(ValueError):
        hook.attempt()


def test_hook_adds_request_tools_when_requested(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    session: ProviderSession,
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
        checkpointer=InMemorySaver(),
        provider_session=session,
    ).attempt()

    assert result.summary == "Checked."
    assert captured["tools"] == []
    document_middleware = next(
        item for item in captured["middleware"] if isinstance(item, DocumentMiddleware)
    )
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
    session: ProviderSession,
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
        checkpointer=InMemorySaver(),
        provider_session=session,
    )

    with pytest.raises(HookError, match=message):
        hook.attempt()


def test_decide_hook_result_accepts_only_declared_branches() -> None:
    model = hooks_module.build_hook_result_model(
        "pre_node.check", ("valid", "invalid")
    )

    assert model.__name__ == "Hook_Result_pre_node_check"
    assert model.model_validate(
        {"summary": "Checked.", "decision": "valid"}
    ).decision == "valid"
    with pytest.raises(ValidationError):
        model.model_validate({"summary": "Checked.", "decision": "maybe"})


def test_non_decide_hook_result_is_plain_hook_result() -> None:
    model = hooks_module.build_hook_result_model("pre_node.check", None)

    assert issubclass(model, HookResult)
    # Without an output schema the field is absent, not null-typed: `extra="forbid"`
    # does the rejecting, so the hook's tool schema stays free of a null-only field.
    assert "structured_result" not in model.model_fields
    with pytest.raises(ValidationError):
        model.model_validate({"summary": "Checked.", "decision": "valid"})
    with pytest.raises(ValidationError):
        model.model_validate(
            {"summary": "Checked.", "structured_result": {"count": 1}}
        )


HOOK_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {"count": {"type": "integer"}},
    "required": ["count"],
    "additionalProperties": False,
}


def test_hook_result_with_output_schema_requires_structured_result() -> None:
    model = hooks_module.build_hook_result_model(
        "post_node.check", None, HOOK_OUTPUT_SCHEMA
    )

    assert model.__name__ == "Hook_Result_post_node_check"
    assert issubclass(model, HookResult)
    result = model.model_validate(
        {"summary": "Counted.", "structured_result": {"count": 2}}
    )
    assert result.structured_result.count == 2
    with pytest.raises(ValidationError):
        model.model_validate({"summary": "Counted."})
    with pytest.raises(ValidationError):
        model.model_validate({"summary": "Counted.", "structured_result": {}})


def test_decide_hook_result_with_output_schema_carries_both() -> None:
    model = hooks_module.build_hook_result_model(
        "pre_node.check", ("valid", "invalid"), HOOK_OUTPUT_SCHEMA
    )

    result = model.model_validate(
        {
            "summary": "Checked.",
            "decision": "valid",
            "structured_result": {"count": 1},
        }
    )
    assert result.decision == "valid"
    assert result.structured_result.count == 1
    with pytest.raises(ValidationError):
        model.model_validate({"summary": "Checked.", "decision": "valid"})


def test_hook_result_base_rejects_structured_result() -> None:
    with pytest.raises(ValidationError):
        HookResult(summary="Checked.", structured_result={"count": 1})


def test_decision_hook_without_output_schema_rejects_structured_result() -> None:
    model = hooks_module.build_hook_result_model(
        "pre_node.check", ("valid", "invalid")
    )

    assert "structured_result" not in model.model_fields
    model.model_validate({"summary": "Checked.", "decision": "valid"})
    with pytest.raises(ValidationError):
        model.model_validate(
            {
                "summary": "Checked.",
                "decision": "valid",
                "structured_result": {"count": 1},
            }
        )
