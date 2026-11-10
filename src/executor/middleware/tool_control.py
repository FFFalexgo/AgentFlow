"""Keep a node agent's tool use on track: prose-only recovery and per-tool limits."""

import threading
from collections import Counter
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
    ToolCallRequest,
)
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from langgraph.types import Command
from pydantic import BaseModel

from executor.tool.tool_utils import tool_config_of

DEFAULT_MAX_NUDGES = 3

NUDGE_TEXT = (
    "That reply was plain text, so it never reached anyone and no work was "
    "recorded. Every turn must be a tool call. Continue the task by calling "
    "the appropriate tool, or call the structured result tool "
    "{result_tool} if the task is finished. Do not answer in prose."
)

# Marks retry messages: kept in state and trajectory, hidden from later model calls.
_RETRY_FLAG = "tool_control_retry"


class NoToolCallError(ValueError):
    """The model kept replying without a tool call after every nudge.

    `messages` holds what this model call produced: each rejected reply, its
    nudge, and the final reply, not the earlier conversation. The runtime
    reads it to write the failed attempt's trajectory.
    """

    def __init__(self, message: str, messages: list[AnyMessage]) -> None:
        super().__init__(message)
        self.messages = messages


class ToolControlMiddleware(AgentMiddleware):
    """Re-prompt the model when it answers in prose instead of calling a tool.

    LangChain forces `tool_choice="any"` for `ToolStrategy` structured output,
    which normally guarantees the agent only stops after the structured-result
    tool call. Some Bedrock models reject or ignore a forced `tool_choice`
    while extended thinking is enabled, and langchain_aws downgrades those to
    `tool_choice="auto"` rather than failing (Claude Haiku 4.5 is downgraded;
    Sonnet 5 keeps the forced choice). A downgraded model may end its turn
    with a bare text message, which terminates the agent loop with no
    structured output at all.

    This middleware catches that case and asks the model again, keeping both
    extended thinking and a reliable structured result.

    Rejected replies and their nudges are returned in the model response, so
    history and trajectory keep them, but they are flagged and removed from the
    messages of every later model call. The retry
    count lives inside one model call, so no extra state is kept. Once
    `max_nudges` nudges have been sent and the last reply is still prose-only,
    `NoToolCallError` is raised and the node attempt fails.

    It also enforces each tool's overlay `max_call_cnt`, read from the config
    attached to the tool at load time (`attach_tool_config`); tools without a
    config or with `None` limits are unlimited. Call counts live on the
    instance, so build one per node attempt. A call past `max_call_cnt` is not
    executed: it returns an `ERROR: ...` tool result, the same text
    `robust_tool`'s recoverable-error boundary produces. That boundary sits
    inside the tool and cannot see this middleware, so the result is built here.
    """

    def __init__(
        self,
        *,
        result_tool: type[BaseModel],
        max_nudges: int = DEFAULT_MAX_NUDGES,
    ) -> None:
        if max_nudges < 1:
            raise ValueError("max_nudges must be at least 1")
        self.max_nudges = max_nudges
        self.nudge_text = NUDGE_TEXT.format(result_tool=result_tool.__name__)
        self._calls: Counter[str] = Counter()
        self._count_lock = threading.Lock()

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        """Retry a prose-only model response until it calls a tool."""

        request = request.override(
            messages=[m for m in request.messages if not m.additional_kwargs.get(_RETRY_FLAG)]
        )
        rejected: list[AnyMessage] = []
        response = handler(request)
        for _ in range(self.max_nudges):
            if not _is_prose_only(response):
                break
            nudge = HumanMessage(content=self.nudge_text)
            rejected.extend([*response.result, nudge])
            response = handler(
                request.override(messages=[*request.messages, *response.result, nudge])
            )
        if _is_prose_only(response):
            raise NoToolCallError(
                f"The model still replied without a tool call after "
                f"{self.max_nudges} nudge(s).",
                [*rejected, *response.result],
            )
        for message in rejected:
            message.additional_kwargs[_RETRY_FLAG] = True
        return ModelResponse(
            result=[*rejected, *response.result],
            structured_response=response.structured_response,
        )

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelResponse:
        """Async variant of `wrap_model_call`."""

        request = request.override(
            messages=[m for m in request.messages if not m.additional_kwargs.get(_RETRY_FLAG)]
        )
        rejected: list[AnyMessage] = []
        response = await handler(request)
        for _ in range(self.max_nudges):
            if not _is_prose_only(response):
                break
            nudge = HumanMessage(content=self.nudge_text)
            rejected.extend([*response.result, nudge])
            response = await handler(
                request.override(messages=[*request.messages, *response.result, nudge])
            )
        if _is_prose_only(response):
            raise NoToolCallError(
                f"The model still replied without a tool call after "
                f"{self.max_nudges} nudge(s).",
                [*rejected, *response.result],
            )
        for message in rejected:
            message.additional_kwargs[_RETRY_FLAG] = True
        return ModelResponse(
            result=[*rejected, *response.result],
            structured_response=response.structured_response,
        )

    def wrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        """Reject calls past the tool's `max_call_cnt`."""

        if (rejected := self._reject_over_budget(request)) is not None:
            return rejected
        return handler(request)

    async def awrap_tool_call(
        self,
        request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], Awaitable[ToolMessage | Command[Any]]],
    ) -> ToolMessage | Command[Any]:
        """Async variant of `wrap_tool_call`."""

        if (rejected := self._reject_over_budget(request)) is not None:
            return rejected
        return await handler(request)

    def _reject_over_budget(self, request: ToolCallRequest) -> ToolMessage | None:
        """Count the call; return an error result instead if it exceeds `max_call_cnt`."""

        config = tool_config_of(request.tool) if request.tool else None
        limit = config.max_call_cnt if config else None
        if limit is None:
            return None
        name = request.tool_call["name"]
        with self._count_lock:
            if self._calls[name] < limit:
                self._calls[name] += 1
                return None
        return ToolMessage(
            content=(
                f"ERROR: Tool {name!r} reached its limit of {limit} call(s) "
                "for this node and was not run. Do not call it again."
            ),
            name=name,
            tool_call_id=request.tool_call["id"],
            status="error",
        )


def _is_prose_only(response: ModelResponse) -> bool:
    """Return True when the turn ends without a tool call.

    Only the last AIMessage is checked, because that is exactly what ends the
    agent loop: LangChain routes on the last AIMessage of the state, and a
    missing tool call there is the failure this middleware exists to prevent.
    Checking whether *any* message called a tool would miss a reply that calls
    a tool and then trails off into prose; requiring *every* message to call
    one would re-prompt a reply that already recovered on its own, since a
    response may carry several AIMessages (this middleware produces such
    responses itself). The last AIMessage rather than the last message, because
    a structured-output turn ends with the result tool's ToolMessage.
    """

    if response.structured_response is not None:
        return False
    ai_messages = [m for m in response.result if isinstance(m, AIMessage)]
    return bool(ai_messages) and not ai_messages[-1].tool_calls
