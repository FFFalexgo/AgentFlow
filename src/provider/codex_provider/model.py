"""LangChain chat-model adapter backed by Codex app-server."""

import json
import threading
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from langchain_core.language_models import BaseChatModel
from langchain_core.language_models.base import LangSmithParams
from langchain_core.messages import AIMessage, BaseMessage, messages_to_dict
from langchain_core.messages.ai import UsageMetadata
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import Runnable
from langchain_core.tools import BaseTool
from langchain_core.utils.function_calling import convert_to_openai_tool
from openai_codex import (
    ApprovalMode,
    Codex,
    CodexConfig,
    ImageInput,
    Sandbox,
    TextInput,
)
from pydantic import Field, PrivateAttr

REQUEST_TIMEOUT_SECONDS = 240

_BASE_INSTRUCTIONS = """You are a chat-model compatibility layer.
Use only the supplied conversation and tool definitions.
Do not inspect files, execute commands, browse, or call app-server tools.
Return exactly one JSON object matching the requested output schema.
"""


class CodexProviderError(RuntimeError):
    """Raised when Codex app-server cannot provide a valid chat turn."""

    usage: UsageMetadata | None = None
    provider_response_id: str | None = None


class CodexAppServerChatModel(BaseChatModel):
    """Expose subscription-backed Codex app-server as a LangChain model."""

    model_name: str | None = Field(default=None, alias="model")
    reasoning_effort: str | None = None
    _client: Codex | None = PrivateAttr(default=None)
    _directory: TemporaryDirectory | None = PrivateAttr(default=None)
    _effective_model_name: str = PrivateAttr(default="subscription-default")
    _effective_reasoning_effort: str = PrivateAttr(default="unspecified")
    _lock: threading.Lock = PrivateAttr(default_factory=threading.Lock)

    @property
    def _llm_type(self) -> str:
        return "codex-app-server"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {
            "model_name": self.model_name or "subscription-default",
            "reasoning_effort": self.reasoning_effort or "model-default",
        }

    def _get_ls_params(
        self,
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> LangSmithParams:
        """Expose the stable provider key used by Deep Agents profiles."""

        params = LangSmithParams(
            ls_provider="codex-app-server",
            ls_model_name=self.model_name or "subscription-default",
            ls_model_type="chat",
        )
        if stop:
            params["ls_stop"] = stop
        return params

    def bind_tools(
        self,
        tools: Sequence[
            dict[str, Any] | type | Callable[..., Any] | BaseTool
        ],
        *,
        tool_choice: str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, AIMessage]:
        """Bind LangChain tools for one app-server chat turn."""

        formatted_tools = [convert_to_openai_tool(tool) for tool in tools]
        return self.bind(
            tools=formatted_tools,
            tool_choice=tool_choice,
            **kwargs,
        )

    def close(self) -> None:
        """Stop the lazily created app-server process, if present."""

        with self._lock:
            if self._client is not None:
                self._client.close()
                self._client = None
            if self._directory is not None:
                self._directory.cleanup()
                self._directory = None

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        tools = kwargs.get("tools", [])
        tool_choice = kwargs.get("tool_choice")
        prompt, images = _build_prompt(messages, tools, tool_choice, stop)
        schema = _turn_schema(tools, tool_choice)
        thread_config = {"web_search": "disabled"}
        if self.reasoning_effort is not None:
            thread_config["model_reasoning_effort"] = self.reasoning_effort

        with self._lock:
            client = self._get_client()
            if self._directory is None:
                self._directory = TemporaryDirectory(prefix="policy-codex-provider-")
            expired = threading.Event()

            def expire_request() -> None:
                expired.set()
                # Close the SDK transport directly; model.close() takes this invocation's lock.
                client.close()

            deadline = threading.Timer(REQUEST_TIMEOUT_SECONDS, expire_request)
            deadline.daemon = True
            deadline.start()
            try:
                thread = client.thread_start(
                    approval_mode=ApprovalMode.deny_all,
                    base_instructions=_BASE_INSTRUCTIONS,
                    config=thread_config,
                    cwd=str(Path(self._directory.name).resolve()),
                    ephemeral=True,
                    model=self.model_name,
                    sandbox=Sandbox.read_only,
                )
                turn_input: str | list[TextInput | ImageInput] = prompt
                if images:
                    turn_input = [TextInput(prompt), *images]
                result = thread.run(
                    turn_input,
                    approval_mode=ApprovalMode.deny_all,
                    output_schema=schema,
                    sandbox=Sandbox.read_only,
                )
            except Exception as error:
                if expired.is_set():
                    raise TimeoutError(f"Codex request exceeded {REQUEST_TIMEOUT_SECONDS} seconds.") from error
                raise
            finally:
                deadline.cancel()
                deadline.join()
                if expired.is_set():
                    self._client = None
            if expired.is_set():
                raise TimeoutError(f"Codex request exceeded {REQUEST_TIMEOUT_SECONDS} seconds.")

        usage: UsageMetadata | None = None
        if result.usage is not None:
            total = result.usage.total
            usage = {
                "input_tokens": total.input_tokens,
                "output_tokens": total.output_tokens,
                "total_tokens": total.total_tokens,
                "input_token_details": {
                    "cache_read": total.cached_input_tokens,
                },
            }
        try:
            if result.final_response is None:
                raise CodexProviderError(
                    "Codex app-server completed without a final response."
                )
            try:
                document = json.loads(result.final_response)
            except json.JSONDecodeError as error:
                raise CodexProviderError(
                    f"Codex app-server returned invalid JSON: {error}"
                ) from error

            message = _message_from_document(
                document,
                allowed_tools={tool["function"]["name"] for tool in tools},
                usage=usage,
                response_metadata={
                    "provider": "codex-app-server",
                    "model_name": self._effective_model_name,
                    "reasoning_effort": self._effective_reasoning_effort,
                    "provider_response_id": result.id,
                    "metrics": {"latencyMs": result.duration_ms or 0},
                },
            )
        except CodexProviderError as error:
            error.usage = usage
            error.provider_response_id = result.id
            raise
        return ChatResult(
            generations=[ChatGeneration(message=message)],
            llm_output={
                "model_name": self._effective_model_name,
                "provider": "codex-app-server",
            },
        )

    def _get_client(self) -> Codex:
        if self._client is not None:
            return self._client

        client = Codex(
            CodexConfig(
                config_overrides=(
                    'web_search="disabled"',
                    'features.shell_tool=false',
                    'features.multi_agent=false',
                    'features.apps=false',
                ),
            )
        )
        account = client.account()
        if account.requires_openai_auth and account.account is None:
            client.close()
            raise CodexProviderError(
                "Codex app-server is not authenticated. Run "
                "'codex login' and sign in with ChatGPT."
            )
        catalog = client.models()
        if self.model_name:
            selected = next(
                (
                    item
                    for item in catalog.data
                    if self.model_name in {item.id, item.model}
                ),
                None,
            )
        else:
            selected = next(
                (item for item in catalog.data if item.is_default),
                None,
            )
        if selected is None:
            client.close()
            raise CodexProviderError(
                f"Codex app-server did not report model {self.model_name!r}."
            )
        self._effective_model_name = selected.model
        if self.reasoning_effort is not None:
            self._effective_reasoning_effort = self.reasoning_effort
        else:
            effort = selected.default_reasoning_effort
            self._effective_reasoning_effort = getattr(
                effort,
                "value",
                str(effort),
            )
        self._client = client
        return client


def _build_prompt(
    messages: Sequence[BaseMessage],
    tools: Sequence[dict[str, Any]],
    tool_choice: Any,
    stop: Sequence[str] | None,
) -> tuple[str, list[ImageInput]]:
    choice = tool_choice if tool_choice is not None else "auto"
    conversation, images = _serialize_messages(messages)
    payload = {
        "conversation": conversation,
        "stop_sequences": list(stop or ()),
        "tool_choice": choice,
        "tools": list(tools),
    }
    prompt = (
        "Produce the next assistant turn for this serialized chat request.\n"
        "Return natural-language content in `content`. If a tool is needed, "
        "return its exact name and its arguments as a JSON-encoded string "
        "in `tool_calls`. Do not "
        "execute the tool yourself. Honor `tool_choice`; `any` or `required` "
        "requires at least one tool call.\n\n"
        + json.dumps(payload, ensure_ascii=False, default=str)
    )
    return prompt, images


def _serialize_messages(
    messages: Sequence[BaseMessage],
) -> tuple[list[dict[str, Any]], list[ImageInput]]:
    """Move embedded image blocks into native app-server image inputs."""

    conversation = messages_to_dict(messages)
    images: list[ImageInput] = []
    for message in conversation:
        data = message.get("data")
        if not isinstance(data, dict):
            continue
        content = data.get("content")
        if not isinstance(content, list):
            continue
        serialized_content: list[Any] = []
        for block in content:
            image_url = _image_data_url(block)
            if image_url is None:
                serialized_content.append(block)
                continue
            images.append(ImageInput(image_url))
            serialized_content.append(
                {
                    "type": "text",
                    "text": f"[Attached image {len(images)}]",
                }
            )
        data["content"] = serialized_content
    return conversation, images


def _image_data_url(block: Any) -> str | None:
    if not isinstance(block, Mapping):
        return None
    if block.get("type") == "image":
        if isinstance(block.get("mime_type"), str) and isinstance(block.get("base64"), str):
            return f"data:{block['mime_type']};base64,{block['base64']}"
        source = block.get("source")
        if not isinstance(source, Mapping) or source.get("type") != "base64":
            return None
        media_type = source.get("media_type")
        encoded = source.get("data")
        if isinstance(media_type, str) and isinstance(encoded, str):
            return f"data:{media_type};base64,{encoded}"
    if block.get("type") == "image_url":
        image_url = block.get("image_url")
        if isinstance(image_url, Mapping):
            image_url = image_url.get("url")
        if isinstance(image_url, str):
            return image_url
    return None


def _turn_schema(
    tools: Sequence[dict[str, Any]],
    tool_choice: Any,
) -> dict[str, Any]:
    names = [tool["function"]["name"] for tool in tools]
    required = (
        isinstance(tool_choice, Mapping)
        or isinstance(tool_choice, str)
        and tool_choice not in {"auto", "none"}
    )
    name_schema: dict[str, Any] = {"type": "string"}
    if names:
        name_schema["enum"] = names

    calls_schema: dict[str, Any] = {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "name": name_schema,
                "arguments": {"type": "string"},
            },
            "required": ["name", "arguments"],
            "additionalProperties": False,
        },
        "minItems": 1 if required else 0,
    }
    if not names:
        calls_schema["maxItems"] = 0

    return {
        "type": "object",
        "properties": {
            "content": {"type": "string"},
            "tool_calls": calls_schema,
        },
        "required": ["content", "tool_calls"],
        "additionalProperties": False,
    }


def _message_from_document(
    document: Any,
    *,
    allowed_tools: set[str],
    usage: UsageMetadata | None,
    response_metadata: Mapping[str, Any] | None = None,
) -> AIMessage:
    if not isinstance(document, Mapping):
        raise CodexProviderError(
            "Codex app-server response must be a JSON object."
        )
    content = document.get("content")
    calls = document.get("tool_calls")
    if not isinstance(content, str) or not isinstance(calls, list):
        raise CodexProviderError(
            "Codex app-server response requires content and tool_calls."
        )

    tool_calls = []
    for call in calls:
        if not isinstance(call, Mapping):
            raise CodexProviderError("Codex returned an invalid tool call.")
        name = call.get("name")
        arguments_json = call.get("arguments")
        try:
            arguments = json.loads(arguments_json)
        except (TypeError, json.JSONDecodeError) as error:
            raise CodexProviderError(
                f"Codex returned invalid arguments for tool {name!r}: {error}"
            ) from error
        if name not in allowed_tools or not isinstance(arguments, Mapping):
            raise CodexProviderError(
                f"Codex returned an unavailable or invalid tool call: {name!r}."
            )
        tool_calls.append(
            {
                "name": name,
                "args": dict(arguments),
                "id": f"call_{uuid4().hex}",
                "type": "tool_call",
            }
        )

    return AIMessage(
        content=content,
        tool_calls=tool_calls,
        usage_metadata=usage,
        response_metadata=dict(response_metadata or {}),
    )
