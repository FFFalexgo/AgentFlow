"""Executor-independent DeepAgent baseline for the shared evaluator."""

import asyncio
import base64
from collections.abc import Callable, Sequence
from typing import Any

from deepagents import create_deep_agent
from langchain.agents.middleware.types import (
    AgentMiddleware, AgentState, ModelCallResult, ModelRequest, hook_config,
)
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
    convert_to_messages,
)
from langchain_core.messages.content import ContentBlock
from langchain_core.tools import BaseTool
from langgraph.errors import GraphRecursionError, NodeCancelledError
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command

from evaluator.contracts import Agent, AgentReport, AgentRequest, ConversationTurn, Tool
from evaluator.tools import build_base_tools
from provider import ModelHandle, ModelSelection, ProviderSession


def _json_message_history(
    messages: Sequence[BaseMessage],
) -> tuple[dict[str, object], ...]:
    return tuple(
        {"type": message.type, "data": message.model_dump(mode="json")}
        for message in messages
    )


class InvalidModelResponseError(ValueError):
    """A model turn violated the dialogue contract and must not be retried."""

    retryable = False

    def __init__(self, message: AIMessage) -> None:
        if message.invalid_tool_calls:
            description = "Invalid agent tool calls."
            response_kind = "malformed_tool_call"
        elif message.tool_calls and message.text.strip():
            description = "A turn cannot contain both customer speech and tool calls."
            response_kind = "mixed_speech_and_tool_call"
        else:
            description = "The agent returned neither customer speech nor a tool call."
            has_reasoning = bool(
                message.additional_kwargs.get("reasoning_content")
                or message.additional_kwargs.get("reasoning_details")
                or any(block["type"] == "reasoning" for block in message.content_blocks)
            )
            response_kind = "reasoning_only" if has_reasoning else "empty"
        super().__init__(description)
        self.diagnostics = {
            "error_code": "invalid_model_response",
            "response_kind": response_kind,
            "retryable": False,
            "usage": message.usage_metadata,
            **{key: message.response_metadata[key] for key in (
                "id", "model_name", "provider", "finish_reason", "native_finish_reason", "cost",
            ) if key in message.response_metadata},
        }


class _CustomerDialogue(AgentMiddleware):
    """Continue one DeepAgent invocation through case-owned customer exchanges."""

    def __init__(
        self, customer_turn: Callable[[str | None], ConversationTurn],
        tools: list[BaseTool], system_prompt: str,
    ) -> None:
        self.customer_turn = customer_turn
        self.domain_tools = tools
        self.tool_names = {tool.name for tool in tools}
        self.system_prompt = system_prompt
        self.status = customer_turn(None).status

    def wrap_model_call(
        self, request: ModelRequest,
        handler: Callable[[ModelRequest], ModelCallResult],
    ) -> ModelCallResult:
        """Expose only native domain tools and policy, without changing global profiles."""
        return handler(request.override(
            tools=self.domain_tools,
            system_message=SystemMessage(content=self.system_prompt),
            tool_choice="auto",
        ))

    def wrap_tool_call(
        self, request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        """Return native-style unavailable-tool errors without executing framework tools."""
        call = request.tool_call
        if call["name"] not in self.tool_names:
            return ToolMessage(
                content=f"Error: Tool '{call['name']}' not found.",
                name=call["name"], tool_call_id=call["id"], status="error",
            )
        return handler(request)

    @hook_config(can_jump_to=["model", "end"])
    def after_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        """Deliver speech exactly once; domain calls retain the normal tool loop."""
        message = state["messages"][-1]
        if not isinstance(message, AIMessage):
            raise ValueError("Invalid agent response/tool calls.")
        if message.invalid_tool_calls:
            raise InvalidModelResponseError(message)
        if message.tool_calls:
            if message.text.strip():
                raise InvalidModelResponseError(message)
            return None
        if not message.text.strip():
            raise InvalidModelResponseError(message)
        turn = self.customer_turn(message.text)
        self.status = turn.status
        if turn.status == "active" and not turn.reply:
            raise ValueError("An active customer turn must provide a reply.")
        return {
            "messages": [HumanMessage(content=turn.reply)] if turn.reply is not None else [],
            "jump_to": "model" if turn.status == "active" else "end",
        }


class BaselineDeepAgent(Agent):
    """Run a provider-resolved chat model through DeepAgent with case-scoped tools.

    Borrows an open provider session; model identity comes from the resolved
    handle. The caller owns cleanup. Each run starts a fresh
    conversation and returns its history for the benchmark runner to persist.
    Cases may supply text, documents, optional interaction tools, or automatic customer text delivery.
    Streaming retains emitted history if the model/tool loop fails.
    """

    def __init__(
        self,
        *,
        system_prompt: str,
        max_steps: int,
        provider_session: ProviderSession,
    ) -> None:
        """Configure a run on models from a borrowed provider session."""
        if max_steps < 1:
            raise ValueError("max_steps must be at least 1.")
        self.provider_session = provider_session
        self.system_prompt = system_prompt
        self.max_steps = max_steps

    async def run(
        self, request: AgentRequest, tools: Sequence[Tool],
    ) -> AgentReport:
        handle: ModelHandle | None = None
        messages = convert_to_messages(request.messages())
        dialogue = None
        base_tools = build_base_tools(tools)
        if request.customer_turn is not None:
            base_tools = [tool for tool in base_tools if tool.name != "ask_customer"]
            dialogue = _CustomerDialogue(request.customer_turn, base_tools, self.system_prompt)
            # Public dialogue supplies the task; wrapper text may describe AgentFlow's tool interface.
            if request.text:
                messages = messages[1:]
            if dialogue.status != "active":
                return AgentReport(
                    execution_id=request.execution_id, status=dialogue.status,
                    history=_json_message_history(messages),
                )
        if request.documents:
            blocks: list[ContentBlock] = []
            if request.text and dialogue is None:
                blocks.append({"type": "text", "text": request.text})
            for document in request.documents:
                media_type = document.media_type.strip().lower()
                blocks.append({"type": "text", "text": f"Attachment: {document.name} ({media_type})"})
                if media_type.startswith("text/") or media_type in {
                    "application/json", "application/xml", "application/yaml",
                } or media_type.endswith(("+json", "+xml")):
                    blocks.append({"type": "text", "text": document.read_bytes().decode("utf-8")})
                else:
                    blocks.append({
                        "type": "image" if media_type.startswith("image/") else "file",
                        "mime_type": media_type,
                        "base64": base64.b64encode(document.read_bytes()).decode("ascii"),
                        "extras": {"filename": document.name},
                    })
            message = HumanMessage(content_blocks=blocks)
            if request.text and dialogue is None:
                messages[0] = message
            else:
                messages.insert(0, message)
        messages = messages or [HumanMessage(content="")]
        try:
            handle = self.provider_session.resolve(ModelSelection("executor"), scope=f"{request.execution_id}/baseline")
            agent = create_deep_agent(
                model=handle.model, tools=base_tools, system_prompt=self.system_prompt, subagents=[],
                middleware=[dialogue] if dialogue is not None else [],
            )
            for state in agent.stream(
                {"messages": messages},
                config={"recursion_limit": self.max_steps},
                stream_mode="values",
            ):
                messages = state["messages"]
        except NodeCancelledError as error:
            raise asyncio.CancelledError() from error
        except Exception as error:
            return AgentReport(
                execution_id=request.execution_id,
                status="max_steps" if dialogue is not None and isinstance(error, GraphRecursionError) else "failed",
                history=_json_message_history(messages),
                diagnostics={
                    "phase": "agent", "exception_type": type(error).__name__,
                    **({"retryable": False} if getattr(error, "retryable", True) is False else {}),
                    **(error.diagnostics if isinstance(error, InvalidModelResponseError) else {}),
                },
                agent_record=handle.metadata if handle is not None else None,
                usage=handle.usage if handle is not None else None,
            )
        return AgentReport(
            execution_id=request.execution_id,
            status=dialogue.status if dialogue is not None else "completed",
            output=next((message.text for message in reversed(messages) if isinstance(message, AIMessage)), ""),
            history=_json_message_history(messages),
            agent_record=handle.metadata,
            usage=handle.usage,
        )
