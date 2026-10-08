"""Construct a boto3 SageMaker Runtime client and an OpenAI-style chat model.

The SageMaker chat model mirrors the ``ChatBedrockConverse`` interface used by
the executor so a graph node can swap providers without changing graph or tool
code. It implements ``bind_tools`` and serializes tool-call/tool-result message
loops. Note: only tested on the lab account.
"""

import json
from collections.abc import Callable, Sequence
from typing import Any

import boto3
from dotenv import load_dotenv
from langchain_aws.chat_models.sagemaker_endpoint import (
    ChatModelContentHandler,
    ChatSagemakerEndpoint,
)
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.messages.tool import ToolCall
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel

from provider.aws_service.settings import (
    DEFAULT_ENV_FILE,
    AWSSettings,
    load_aws_settings,
)


def create_sagemaker_client(
    settings: AWSSettings,
    *,
    session: Any | None = None,
) -> Any:
    """Create the shared SageMaker Runtime client."""

    if session is None:
        load_dotenv(DEFAULT_ENV_FILE, override=False)
        session = boto3.Session()
    return session.client(
        "sagemaker-runtime",
        **settings.sagemaker_client_arguments,
    )


def _to_openai_block(block: dict[str, Any]) -> dict[str, Any]:
    block_type = block.get("type")
    if block_type == "text":
        return {"type": "text", "text": block["text"]}
    if block_type == "image":
        source = block["source"]
        if source.get("type") != "base64":
            raise ValueError(
                f"Unsupported image source type for SageMaker endpoint: {source.get('type')!r}"
            )
        data_uri = f"data:{source['media_type']};base64,{source['data']}"
        return {"type": "image_url", "image_url": {"url": data_uri}}
    raise ValueError(f"Unsupported content block type for SageMaker endpoint: {block_type!r}")


def _to_openai_content(content: str | list[Any]) -> Any:
    if isinstance(content, str):
        return content
    return [
        block if isinstance(block, str) else _to_openai_block(block)
        for block in content
    ]


def _to_openai_tool(tool: dict[str, Any]) -> dict[str, Any]:
    """Normalize a tool (Bedrock toolSpec or OpenAI function) to OpenAI form."""

    if tool.get("type") == "function":
        return tool
    spec = tool.get("toolSpec", tool)
    input_schema = spec.get("inputSchema", {})
    parameters = input_schema.get("json", input_schema)
    return {
        "type": "function",
        "function": {
            "name": spec["name"],
            "description": spec.get("description", ""),
            "parameters": parameters,
        },
    }


def _to_openai_tool_call(tool_call: ToolCall) -> dict[str, Any]:
    return {
        "id": tool_call.get("id"),
        "type": "function",
        "function": {
            "name": tool_call["name"],
            "arguments": json.dumps(tool_call.get("args", {})),
        },
    }


def _to_openai_messages(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    """Serialize LangChain messages to OpenAI chat format, including tool loops."""

    result: list[dict[str, Any]] = []
    for message in messages:
        if isinstance(message, SystemMessage):
            result.append({"role": "system", "content": message.content})
        elif isinstance(message, HumanMessage):
            result.append({"role": "user", "content": message.content})
        elif isinstance(message, AIMessage):
            entry: dict[str, Any] = {
                "role": "assistant",
                "content": message.content or "",
            }
            if message.tool_calls:
                entry["tool_calls"] = [_to_openai_tool_call(call) for call in message.tool_calls]
            result.append(entry)
        elif isinstance(message, ToolMessage):
            result.append(
                {
                    "role": "tool",
                    "tool_call_id": message.tool_call_id,
                    "content": message.content,
                }
            )
        else:
            raise ValueError(f"Unsupported message type for SageMaker endpoint: {type(message)!r}")
    return result


def _format_tool_choice(tool_choice: Any) -> Any:
    if isinstance(tool_choice, str):
        if tool_choice in ("auto", "none", "required"):
            return tool_choice
        if tool_choice == "any":
            return "required"
        return {"type": "function", "function": {"name": tool_choice}}
    if tool_choice is True:
        return "required"
    return tool_choice


class SagemakerOpenAIContentHandler(ChatModelContentHandler):
    """Translate chat messages to/from a SageMaker vLLM OpenAI-style API."""

    content_type = "application/json"
    accepts = "application/json"

    def transform_input(
        self, prompt: list[dict[str, Any]], model_kwargs: dict[str, Any]
    ) -> bytes:
        payload: dict[str, Any] = {
            "messages": [self._convert_message(message) for message in prompt],
            "max_tokens": model_kwargs.get("max_tokens", 1024),
            "temperature": model_kwargs.get("temperature", 0.2),
            "chat_template_kwargs": {
                "enable_thinking": model_kwargs.get("enable_thinking", False)
            },
        }
        tools = model_kwargs.get("tools")
        if tools:
            payload["tools"] = [_to_openai_tool(tool) for tool in tools]
            tool_choice = model_kwargs.get("tool_choice")
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        return json.dumps(payload).encode("utf-8")

    def _convert_message(self, message: dict[str, Any]) -> dict[str, Any]:
        converted: dict[str, Any] = {
            "role": message["role"],
            "content": _to_openai_content(message["content"]),
        }
        if message.get("tool_calls"):
            converted["tool_calls"] = message["tool_calls"]
        if message.get("tool_call_id") is not None:
            converted["tool_call_id"] = message["tool_call_id"]
        return converted

    def transform_output(self, output: Any) -> AIMessage:
        body = json.loads(output.read().decode("utf-8"))
        try:
            message = body["choices"][0]["message"]
        except (KeyError, IndexError) as error:
            raise ValueError(
                f"Unexpected SageMaker endpoint response shape: {body}"
            ) from error
        return AIMessage(
            content=message.get("content") or "",
            tool_calls=self._parse_tool_calls(message.get("tool_calls")),
        )

    def _parse_tool_calls(self, raw_calls: Any) -> list[ToolCall]:
        """Convert OpenAI tool_calls into LangChain ToolCall entries."""

        if not raw_calls:
            return []
        tool_calls: list[ToolCall] = []
        for raw in raw_calls:
            function = raw.get("function", {})
            arguments = function.get("arguments", "{}")
            if isinstance(arguments, str):
                arguments = json.loads(arguments) if arguments else {}
            tool_calls.append(
                ToolCall(
                    name=function.get("name", ""),
                    args=arguments,
                    id=raw.get("id"),
                )
            )
        return tool_calls


class ChatSagemakerOpenAI(ChatSagemakerEndpoint):
    """SageMaker vLLM endpoint with ``bind_tools`` and tool-loop parity.

    Serializes assistant tool calls and tool results in OpenAI format so the
    executor can drive it exactly like ``ChatBedrockConverse``.
    """

    def bind_tools(
        self,
        tools: Sequence[
            dict[str, Any] | type | Callable[..., Any] | BaseTool | type[BaseModel]
        ],
        *,
        tool_choice: Any | None = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, BaseMessage]:
        formatted_tools = [convert_to_openai_tool(tool) for tool in tools]
        if tool_choice is not None:
            kwargs["tool_choice"] = _format_tool_choice(tool_choice)
        return self.bind(tools=formatted_tools, **kwargs)

    def _format_messages_request(
        self, messages: list[BaseMessage], **kwargs: Any
    ) -> dict[str, Any]:
        model_kwargs = {**(self.model_kwargs or {}), **kwargs}
        endpoint_kwargs = self.endpoint_kwargs or {}
        invocation_params: dict[str, Any] = {
            "EndpointName": self.endpoint_name,
            "Body": self.content_handler.transform_input(
                _to_openai_messages(messages), model_kwargs
            ),
            "ContentType": self.content_handler.content_type,
            "Accept": self.content_handler.accepts,
            **endpoint_kwargs,
        }
        if self.inference_component_name:
            invocation_params["InferenceComponentName"] = self.inference_component_name
        return invocation_params


def create_sagemaker_chat_model(
    *,
    endpoint_name: str,
    settings: AWSSettings | None = None,
    client: Any | None = None,
    model_kwargs: dict[str, Any] | None = None,
) -> ChatSagemakerOpenAI:
    """Build a BaseChatModel for an OpenAI-style SageMaker chat endpoint."""

    if settings is None:
        settings = load_aws_settings()
    if client is None:
        client = create_sagemaker_client(settings)
    return ChatSagemakerOpenAI(
        endpoint_name=endpoint_name,
        client=client,
        content_handler=SagemakerOpenAIContentHandler(),
        model_kwargs=model_kwargs or {},
    )
