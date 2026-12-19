"""Construct a boto3 SageMaker Runtime client and an OpenAI-style chat model.

The SageMaker chat model mirrors the ``ChatBedrockConverse`` interface used by
the executor so a graph node can swap providers without changing graph or tool
code. It implements ``bind_tools`` and serializes tool-call/tool-result message
loops. Note: only tested on the lab account.
"""

import json
from collections.abc import Callable, Generator, Sequence
from typing import Any

import boto3
from dotenv import load_dotenv
from langchain_aws.chat_models.sagemaker_endpoint import (
    ChatLineIterator,
    ChatModelContentHandler,
    ChatSagemakerEndpoint,
)
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import (
    AIMessage,
    AIMessageChunk,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.messages.tool import ToolCall, ToolCallChunk
from langchain_core.messages.ai import UsageMetadata, add_usage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import BaseModel

from provider.aws_service.errors import aws_invocation_errors
from provider.usage import model_usage, openai_usage_metadata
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
    """Convert a text or base64 image block into OpenAI content format.

    Raises:
        ValueError: The block type or image source type is unsupported.
    """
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


def _reasoning_block(text: str) -> dict[str, Any]:
    """Build the reasoning block shape Bedrock uses for its thinking content."""

    return {"type": "reasoning_content", "reasoning_content": {"text": text, "signature": ""}}


def _is_reasoning_block(block: Any) -> bool:
    return isinstance(block, dict) and block.get("type") == "reasoning_content"


def _index_thinking_blocks(message: AIMessageChunk) -> AIMessageChunk:
    """Express streamed reasoning and answer text as indexed content blocks.

    LangChain merges list content by block index, so reasoning (index 0) and
    answer text (index 1) stay separate across chunks. Mixing plain-string and
    list chunks would leave bare strings that trajectory normalization skips.
    """

    blocks: list[dict[str, Any]] = []
    reasoning = message.additional_kwargs.get("reasoning_content")
    if reasoning:
        blocks.append({**_reasoning_block(reasoning), "index": 0})
    if message.content:
        blocks.append({"type": "text", "text": message.content, "index": 1})
    return message.model_copy(update={"content": blocks, "additional_kwargs": {}})


def _to_openai_content(content: str | list[Any]) -> Any:
    """Preserve plain text or convert each structured content block.

    Reasoning blocks are not sent back to the model.
    """

    if isinstance(content, str):
        return content
    kept = [block for block in content if not _is_reasoning_block(block)]
    if content and not kept:
        return ""
    return [
        block if isinstance(block, str) else _to_openai_block(block)
        for block in kept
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
    """Serialize a LangChain tool call with JSON-encoded function arguments."""

    return {
        "id": tool_call.get("id"),
        "type": "function",
        "function": {
            "name": tool_call["name"],
            "arguments": json.dumps(tool_call.get("args", {})),
        },
    }


def _split_tool_result_images(content: Any) -> tuple[Any, list[dict[str, Any]]]:
    """Pull image blocks out of a tool result, returning the remainder and the images.

    This vLLM endpoint's chat template cannot place an image inside a "tool"
    role message: it fails the whole request with an internal
    "Failed to apply prompt replacement for mm_items['image'][0]" error
    instead of rendering it. A tool like `read_request_document` can return
    image content blocks (observed from `DocumentMiddleware`), so those blocks
    are moved to a synthetic following "user" message instead, which the
    template does support.
    """

    if not isinstance(content, list):
        return content, []
    images = [
        block for block in content
        if isinstance(block, dict) and block.get("type") == "image"
    ]
    if not images:
        return content, []
    remainder = [
        block for block in content
        if not (isinstance(block, dict) and block.get("type") == "image")
    ]
    return remainder or "Image content follows in the next message.", images


def _to_openai_messages(messages: Sequence[BaseMessage]) -> list[dict[str, Any]]:
    """Serialize LangChain messages to OpenAI chat format, including tool loops."""

    result: list[dict[str, Any]] = []
    for message in messages:
        if isinstance(message, SystemMessage):
            result.append({"role": "system", "content": message.content})
        elif isinstance(message, HumanMessage):
            result.append({"role": "user", "content": message.content})
        elif isinstance(message, AIMessage):
            content = message.content
            if isinstance(content, list):
                calls = {call["id"]: call for call in message.tool_calls}
                preserved = []
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_use":
                        call = calls.get(block.get("id"))
                        if call is None or call["name"] != block.get("name") or call["args"] != block.get("input"):
                            raise ValueError("Assistant tool-use content conflicts with normalized tool calls.")
                        # The same call is serialized once in tool_calls below.
                        continue
                    preserved.append(block)
                content = preserved
            entry: dict[str, Any] = {
                "role": "assistant",
                "content": content or "",
            }
            if message.tool_calls:
                entry["tool_calls"] = [_to_openai_tool_call(call) for call in message.tool_calls]
            result.append(entry)
        elif isinstance(message, ToolMessage):
            content, images = _split_tool_result_images(message.content)
            result.append(
                {
                    "role": "tool",
                    "tool_call_id": message.tool_call_id,
                    "content": content,
                }
            )
            if images:
                result.append({"role": "user", "content": images})
        else:
            raise ValueError(f"Unsupported message type for SageMaker endpoint: {type(message)!r}")
    return result


def _format_tool_choice(tool_choice: Any) -> Any:
    """Translate LangChain tool-choice aliases into OpenAI request values."""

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
    """Translate chat messages to/from a SageMaker vLLM OpenAI-style API.

    SageMaker's non-streaming ``invoke_endpoint`` hard-caps total processing
    time at 60 seconds; concurrent or slow (e.g. multimodal) requests can
    exceed that and fail with "invocation timed out" even though the model
    is still working. ``invoke_endpoint_with_response_stream`` has no such
    cap, so this handler requests server-sent-event streaming by default and
    parses both the complete response (``transform_output`` given a
    body with ``.read()``) and individual streamed delta lines (given raw
    bytes, with no ``.read()``).
    """

    content_type = "application/json"
    accepts = "application/json"

    def __init__(self, *, streaming: bool = True) -> None:
        """Set whether serialized requests ask for server-sent-event streaming."""

        self.streaming = streaming

    def transform_input(
        self, prompt: list[dict[str, Any]], model_kwargs: dict[str, Any]
    ) -> bytes:
        """Encode messages and supported inference options as UTF-8 JSON.

        Include streaming, tool definitions, and tool choice when configured.
        Missing token, temperature, and thinking options use local defaults.
        """
        payload: dict[str, Any] = {
            "messages": [self._convert_message(message) for message in prompt],
            "max_tokens": model_kwargs.get("max_tokens", 1024),
            "temperature": model_kwargs.get("temperature", 0.2),
            "chat_template_kwargs": {
                "enable_thinking": model_kwargs.get("enable_thinking", False)
            },
        }
        if self.streaming:
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}
        tools = model_kwargs.get("tools")
        if tools:
            payload["tools"] = [_to_openai_tool(tool) for tool in tools]
            tool_choice = model_kwargs.get("tool_choice")
            if tool_choice is not None:
                payload["tool_choice"] = tool_choice
        return json.dumps(payload).encode("utf-8")

    def _convert_message(self, message: dict[str, Any]) -> dict[str, Any]:
        """Convert message content while preserving tool calls and result IDs."""

        converted: dict[str, Any] = {
            "role": message["role"],
            "content": _to_openai_content(message["content"]),
        }
        if message.get("tool_calls"):
            converted["tool_calls"] = message["tool_calls"]
        if message.get("tool_call_id") is not None:
            converted["tool_call_id"] = message["tool_call_id"]
        return converted

    def transform_output(self, output: Any) -> AIMessage | AIMessageChunk:
        """Parse a complete response body or one streamed SSE line.

        ``_generate`` passes a body exposing ``.read()``; ``_stream`` passes
        one already-decoded line of bytes at a time (no ``.read()``).
        """

        if hasattr(output, "read"):
            return self._transform_complete(output.read().decode("utf-8"))
        return self._transform_stream_line(
            output.decode("utf-8") if isinstance(output, bytes) else str(output)
        )
    def _transform_complete(self, raw: str) -> AIMessage:
        """Parse the first completion choice into a message and tool calls.

        Raises:
            ValueError: The response is invalid JSON or lacks a first message.
        """
        body = json.loads(raw)
        try:
            message = body["choices"][0]["message"]
        except (KeyError, IndexError) as error:
            raise ValueError(
                f"Unexpected SageMaker endpoint response shape: {body}"
            ) from error
        usage = openai_usage_metadata(body.get("usage"))
        metrics = model_usage(usage)
        content: Any = message.get("content") or ""
        reasoning = message.get("reasoning")
        if reasoning:
            content = [_reasoning_block(reasoning)]
            if message.get("content"):
                content.append({"type": "text", "text": message["content"]})
        return AIMessage(
            content=content,
            tool_calls=self._parse_tool_calls(message.get("tool_calls")),
            id=body.get("id"),
            usage_metadata=usage,
            response_metadata={"model_usage": metrics} if metrics is not None else {},
        )

    def _transform_stream_line(self, line: str) -> AIMessageChunk:
        """Parse one SSE delta, preserving text and incremental tool calls.

        Empty lines, completion markers, and absent choices yield empty chunks.
        Invalid JSON raises ValueError.
        """
        line = line.strip()
        if line.startswith("data:"):
            line = line[len("data:") :].strip()
        if not line or line == "[DONE]":
            return AIMessageChunk(content="")
        body = json.loads(line)
        choices = body.get("choices") or []
        if not choices:
            return AIMessageChunk(
                content="", id=body.get("id"),
                usage_metadata=openai_usage_metadata(body.get("usage")),
            )
        delta = choices[0].get("delta", {})
        tool_call_chunks = [
            ToolCallChunk(
                name=raw.get("function", {}).get("name"),
                args=raw.get("function", {}).get("arguments"),
                id=raw.get("id"),
                index=raw.get("index"),
            )
            for raw in delta.get("tool_calls") or []
        ]
        reasoning = delta.get("reasoning")
        return AIMessageChunk(
            content=delta.get("content") or "", tool_call_chunks=tool_call_chunks,
            additional_kwargs={"reasoning_content": reasoning} if reasoning else {},
            id=body.get("id"), usage_metadata=openai_usage_metadata(body.get("usage")),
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

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Generate a chat result using the configured streaming mode.

        Nonstreaming calls close the response body and apply stop sequences
        locally. Expected AWS SDK failures become ProviderInvocationError.
        """
        if self.streaming:
            return super()._generate(messages, stop, run_manager, **kwargs)
        params = self._format_messages_request(messages, **kwargs)
        with aws_invocation_errors("sagemaker", self.endpoint_name):
            response = self.client.invoke_endpoint(**params)
            body = response["Body"]
            try:
                message = self.content_handler.transform_output(body)
            finally:
                body.close()
        if stop:
            for token in stop:
                if isinstance(message.content, str):
                    message.content = message.content.split(token, 1)[0]
        return ChatResult(generations=[ChatGeneration(message=message)])

    def bind_tools(
        self,
        tools: Sequence[
            dict[str, Any] | type | Callable[..., Any] | BaseTool | type[BaseModel]
        ],
        *,
        tool_choice: Any | None = None,
        **kwargs: Any,
    ) -> Runnable[LanguageModelInput, BaseMessage]:
        """Bind OpenAI-formatted tools and a normalized tool-choice option."""

        formatted_tools = [convert_to_openai_tool(tool) for tool in tools]
        if tool_choice is not None:
            kwargs["tool_choice"] = _format_tool_choice(tool_choice)
        return self.bind(tools=formatted_tools, **kwargs)

    def _format_messages_request(
        self, messages: list[BaseMessage], **kwargs: Any
    ) -> dict[str, Any]:
        """Build runtime invocation arguments from messages and model options.

        Per-call options override configured inference parameters. Include
        endpoint options and an inference component name when configured.
        """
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

    def _stream(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> Generator[ChatGenerationChunk, None, None]:
        """Stream and yield every delta, including tool-call-only chunks.

        ``ChatSagemakerEndpoint._stream`` only yields a chunk when it has text
        content or usage metadata, silently dropping delta chunks that carry
        only ``tool_call_chunks`` (empty content, as OpenAI-style tool-calling
        deltas commonly are). That drops every chunk of a pure tool-call
        response, so this override yields whenever a chunk carries content,
        usage, or tool-call data.
        """

        invocation_params = self._format_messages_request(messages=messages, **kwargs)
        thinking = bool({**(self.model_kwargs or {}), **kwargs}.get("enable_thinking"))
        usage: UsageMetadata | None = None
        with aws_invocation_errors("sagemaker", self.endpoint_name):
            resp = self.client.invoke_endpoint_with_response_stream(**invocation_params)
            body = resp["Body"]
            try:
                for line in ChatLineIterator(body):
                    message = self.content_handler.transform_output(line)
                    if not isinstance(message, AIMessageChunk):
                        message = AIMessageChunk(content=message.content or "")
                    if thinking:
                        message = _index_thinking_blocks(message)
                    if not (message.content or message.tool_call_chunks or message.usage_metadata):
                        continue
                    if message.usage_metadata is not None:
                        usage = add_usage(usage, message.usage_metadata)
                    generation_chunk = ChatGenerationChunk(message=message)
                    if run_manager:
                        run_manager.on_llm_new_token(
                            generation_chunk.text, chunk=generation_chunk
                        )
                    yield generation_chunk
            finally:
                close = getattr(body, "close", None)
                if close is not None:
                    close()
        if usage is not None:
            yield ChatGenerationChunk(message=AIMessageChunk(
                content="", response_metadata={"model_usage": model_usage(usage)},
            ))


def create_sagemaker_chat_model(
    *,
    endpoint_name: str,
    settings: AWSSettings | None = None,
    client: Any | None = None,
    model_kwargs: dict[str, Any] | None = None,
    streaming: bool = True,
) -> ChatSagemakerOpenAI:
    """Build a BaseChatModel for an OpenAI-style SageMaker chat endpoint.

    Streaming is on by default: SageMaker's non-streaming ``invoke_endpoint``
    hard-caps total processing time at 60 seconds, which concurrent or slow
    (e.g. multimodal) requests can exceed, failing with "invocation timed
    out" even though the model is still working.
    ``invoke_endpoint_with_response_stream`` has no such cap.
    """

    if client is None:
        if settings is None:
            settings = load_aws_settings()
        client = create_sagemaker_client(settings)
    return ChatSagemakerOpenAI(
        endpoint_name=endpoint_name,
        client=client,
        content_handler=SagemakerOpenAIContentHandler(streaming=streaming),
        model_kwargs=model_kwargs or {},
        streaming=streaming,
        profile={
            "text_inputs": True, "image_inputs": True, "pdf_inputs": False,
            "audio_inputs": False, "video_inputs": False, "tool_calling": True,
            "tool_choice": True, "tool_call_streaming": True, "structured_output": False,
        },
    )
