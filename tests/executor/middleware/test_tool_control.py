"""ToolControlMiddleware prose-nudge behavior (src/executor/middleware/tool_control.py)."""

import asyncio
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain.agents.middleware.types import ModelResponse
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.tools import tool
from pydantic import BaseModel, Field

from executor.middleware.tool_control import NUDGE_TEXT, NoToolCallError, ToolControlMiddleware
from executor.tool import ToolConfig
from executor.tool.tool_utils import attach_tool_config


class Result(BaseModel):
    summary: str


TASK = HumanMessage("do the task")


def _prose(text: str) -> AIMessage:
    return AIMessage(text)


def _structured_call(call_id: str = "call-1") -> AIMessage:
    return AIMessage("", tool_calls=[{"name": "Result", "args": {"summary": "ok"}, "id": call_id}])


def _nudge() -> HumanMessage:
    return HumanMessage(NUDGE_TEXT.format(result_tool="Result"))


class _FakeRequest:
    """Exposes the attributes the middleware reads and overrides."""

    def __init__(self, messages: list[AnyMessage]) -> None:
        self.messages = list(messages)

    def override(self, *, messages: list[AnyMessage]) -> "_FakeRequest":
        return _FakeRequest(messages)


class _ReplyHandler:
    """Returns queued model responses and records the messages each call received."""

    def __init__(self, replies: list[ModelResponse]) -> None:
        self.replies = list(replies)
        self.inputs: list[list[AnyMessage]] = []

    def __call__(self, request: _FakeRequest) -> ModelResponse:
        self.inputs.append(list(request.messages))
        return self.replies.pop(0)

    async def acall(self, request: _FakeRequest) -> ModelResponse:
        return self(request)


def _prose_response(text: str) -> ModelResponse:
    return ModelResponse(result=[AIMessage(text)])


def _structured_response() -> ModelResponse:
    call = AIMessage("", tool_calls=[{"name": "Result", "args": {"summary": "ok"}, "id": "call-1"}])
    return ModelResponse(result=[call], structured_response=Result(summary="ok"))


def _tool_response() -> ModelResponse:
    call = AIMessage("", tool_calls=[{"name": "lookup", "args": {}, "id": "call-2"}])
    return ModelResponse(result=[call])


def _middleware(max_nudges: int = 2) -> ToolControlMiddleware:
    return ToolControlMiddleware(result_tool=Result, max_nudges=max_nudges)


def test_structured_first_turn_is_not_nudged() -> None:
    handler = _ReplyHandler([_structured_response()])

    response = _middleware().wrap_model_call(_FakeRequest([TASK]), handler)

    assert len(handler.inputs) == 1
    assert response.structured_response == Result(summary="ok")


def test_tool_call_turn_is_not_nudged() -> None:
    handler = _ReplyHandler([_tool_response()])

    _middleware().wrap_model_call(_FakeRequest([TASK]), handler)

    assert len(handler.inputs) == 1


def test_mixed_reply_with_a_tool_call_is_not_nudged() -> None:
    mixed = ModelResponse(result=[AIMessage("checking"), *_tool_response().result])
    handler = _ReplyHandler([mixed])

    _middleware().wrap_model_call(_FakeRequest([TASK]), handler)

    assert len(handler.inputs) == 1


def test_prose_reply_is_retried_and_returned_with_its_nudge() -> None:
    prose = _prose_response("I am done.")
    handler = _ReplyHandler([prose, _structured_response()])

    response = _middleware().wrap_model_call(_FakeRequest([TASK]), handler)

    assert [m.content for m in handler.inputs[1]] == [TASK.content, "I am done.", _nudge().content]
    assert all(m.additional_kwargs.get("tool_control_retry") for m in response.result[:2])
    assert response.structured_response == Result(summary="ok")


def test_each_retry_sees_original_request_and_only_the_latest_rejection() -> None:
    first, second = _prose_response("first"), _prose_response("second")
    handler = _ReplyHandler([first, second, _structured_response()])

    response = _middleware().wrap_model_call(_FakeRequest([TASK]), handler)

    assert [m.content for m in handler.inputs[1]] == [TASK.content, "first", _nudge().content]
    assert [m.content for m in handler.inputs[2]] == [TASK.content, "second", _nudge().content]
    assert [m.content for m in response.result[:4]] == ["first", _nudge().content, "second", _nudge().content]


def test_cap_raises_when_the_last_reply_is_still_prose() -> None:
    handler = _ReplyHandler([_prose_response("one"), _prose_response("two"), _prose_response("three")])

    with pytest.raises(NoToolCallError, match="after 2 nudge") as raised:
        _middleware(max_nudges=2).wrap_model_call(_FakeRequest([TASK]), handler)

    assert len(handler.inputs) == 3
    assert raised.value.messages == [
        AIMessage("one"),
        _nudge(),
        AIMessage("two"),
        _nudge(),
        AIMessage("three"),
    ]


def test_async_cap_raises_when_the_last_reply_is_still_prose() -> None:
    handler = _ReplyHandler([_prose_response("one"), _prose_response("two")])

    with pytest.raises(NoToolCallError, match="without a tool call"):
        asyncio.run(_middleware(max_nudges=1).awrap_model_call(_FakeRequest([TASK]), handler.acall))


def test_async_retry_matches_sync() -> None:
    sync = _middleware().wrap_model_call(
        _FakeRequest([TASK]),
        _ReplyHandler([_prose_response("I am done."), _structured_response()]),
    )
    handler = _ReplyHandler([_prose_response("I am done."), _structured_response()])

    response = asyncio.run(_middleware().awrap_model_call(_FakeRequest([TASK]), handler.acall))

    assert response.result == sync.result
    assert response.structured_response == sync.structured_response


def test_rejects_non_positive_max_nudges() -> None:
    with pytest.raises(ValueError):
        ToolControlMiddleware(result_tool=Result, max_nudges=0)


class _ScriptedModel(BaseChatModel):
    """Returns queued replies in order and records the input size of each call."""

    script: list[AIMessage]
    calls: list[int] = Field(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> "_ScriptedModel":
        return self

    def _generate(self, messages: list[AnyMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        self.calls.append(len(messages))
        return ChatResult(generations=[ChatGeneration(message=self.script.pop(0))])


@tool
def noop() -> str:
    """Do nothing."""
    return "ok"


def _agent(model: _ScriptedModel, max_nudges: int = 2) -> Any:
    return create_agent(
        model=model,
        tools=[noop],
        middleware=[ToolControlMiddleware(result_tool=Result, max_nudges=max_nudges)],
        response_format=ToolStrategy(Result),
    )


def test_prose_retries_end_in_structured_result_and_stay_in_state() -> None:
    model = _ScriptedModel(script=[_prose("P1"), _prose("P2"), _structured_call()])

    out = _agent(model).invoke({"messages": [TASK]})

    assert len(model.calls) == 3
    assert out["structured_response"] == Result(summary="ok")
    assert [m.content for m in out["messages"] if isinstance(m, AIMessage)][:2] == ["P1", "P2"]
    assert sum(1 for m in out["messages"] if m.content == _nudge().content) == 2


def test_retries_are_hidden_from_later_model_calls() -> None:
    model = _ScriptedModel(script=[_prose("P1"), _tool_call("c1"), _structured_call()])

    _agent(model).invoke({"messages": [TASK]})

    # The task; the retry (task, rejected reply, nudge); then task, tool call, tool result.
    assert model.calls == [1, 3, 3]


def test_cap_raises_through_the_agent_when_every_reply_is_prose() -> None:
    model = _ScriptedModel(script=[_prose("P1"), _prose("P2"), _prose("P3")])

    with pytest.raises(ValueError, match="without a tool call"):
        _agent(model).invoke({"messages": [TASK]})

    assert len(model.calls) == 3


def test_async_run_retries_like_sync() -> None:
    model = _ScriptedModel(script=[_prose("P1"), _structured_call()])

    out = asyncio.run(_agent(model).ainvoke({"messages": [TASK]}))

    assert len(model.calls) == 2
    assert out["structured_response"] == Result(summary="ok")


def _tool_call(call_id: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": "noop", "args": {}, "id": call_id}])


def _limited_agent(model: _ScriptedModel, max_call_cnt: int | None) -> Any:
    limited = attach_tool_config(noop, ToolConfig("tools/x.py:noop", max_call_cnt=max_call_cnt))
    return create_agent(
        model=model,
        tools=[limited],
        middleware=[ToolControlMiddleware(result_tool=Result)],
        response_format=ToolStrategy(Result),
    )


def test_calls_past_max_call_cnt_return_an_error_result_instead_of_running() -> None:
    model = _ScriptedModel(script=[_tool_call("c1"), _tool_call("c2"), _structured_call()])

    out = _limited_agent(model, max_call_cnt=1).invoke({"messages": [TASK]})

    results = [m for m in out["messages"] if isinstance(m, ToolMessage) and m.name == "noop"]
    assert [m.content for m in results][0] == "ok"
    assert results[1].content.startswith("ERROR: Tool 'noop' reached its limit of 1")
    assert out["structured_response"] == Result(summary="ok")


def test_unset_max_call_cnt_is_unlimited() -> None:
    model = _ScriptedModel(script=[_tool_call("c1"), _tool_call("c2"), _structured_call()])

    out = _limited_agent(model, max_call_cnt=None).invoke({"messages": [TASK]})

    results = [m for m in out["messages"] if isinstance(m, ToolMessage) and m.name == "noop"]
    assert [m.content for m in results] == ["ok", "ok"]


def test_async_calls_past_max_call_cnt_are_rejected() -> None:
    model = _ScriptedModel(script=[_tool_call("c1"), _tool_call("c2"), _structured_call()])

    out = asyncio.run(_limited_agent(model, max_call_cnt=1).ainvoke({"messages": [TASK]}))

    results = [m for m in out["messages"] if isinstance(m, ToolMessage) and m.name == "noop"]
    assert results[1].content.startswith("ERROR:")
