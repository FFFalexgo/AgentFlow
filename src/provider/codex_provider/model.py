"""LangChain chat-model adapter backed by Codex app-server."""

import json
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

from langchain_core.callbacks import CallbackManagerForLLMRun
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
    CodexError,
    ImageInput,
    RetryLimitExceededError,
    Sandbox,
    ServerBusyError,
    TextInput,
    TransportClosedError,
)
from pydantic import Field, PrivateAttr

from provider.errors import ProviderInvocationError, ProviderUnavailableError
from provider.usage import model_usage, normalize_latency_ms

REQUEST_TIMEOUT_SECONDS = 240

_BASE_INSTRUCTIONS = """You are a chat-model compatibility layer.
Use only the supplied conversation and tool definitions.
Do not inspect files, execute commands, browse, or call app-server tools.
Return exactly one JSON object matching the requested output schema.
"""


class CodexProviderError(ProviderInvocationError):
    """Raised when Codex app-server cannot provide a valid chat turn."""

    @property
    def provider_response_id(self) -> str | None:
        """Compatibility spelling for the public response identifier."""

        return self.response_id

    @provider_response_id.setter
    def provider_response_id(self, value: str | None) -> None:
        """Set the public response ID through its compatibility alias.

        Raises:
            ValueError: A supplied identifier is not a nonblank string.
        """
        if value is not None and (not isinstance(value, str) or not value.strip()):
            raise ValueError("response_id must be nonempty when supplied.")
        self.response_id = value


class CodexClientPool:
    """Lease idle app servers exclusively to handles with matching model settings."""

    def __init__(self) -> None:
        self._idle: list[tuple[Codex, str, str]] = []
        self._lock = threading.Lock()
        self._closed = False

    def take(self) -> tuple[Codex, str, str] | None:
        """Take an authenticated client and its discovered model settings if available."""
        with self._lock:
            if self._closed:
                raise ProviderUnavailableError("Codex provider session is closed.", provider="codex")
            return self._idle.pop() if self._idle else None

    def release(self, client: Codex, model: str, effort: str) -> None:
        """Return a healthy client after its request deadline has been disarmed."""
        with self._lock:
            if not self._closed:
                self._idle.append((client, model, effort))
                return
        client.close()

    def close(self) -> None:
        """Close idle processes and retire any outstanding clients on return."""
        with self._lock:
            self._closed = True
            idle, self._idle = self._idle, []
        with ExitStack() as stack:
            for client, _, _ in idle:
                stack.callback(client.close)


class CodexAppServerChatModel(BaseChatModel):
    """Expose subscription-backed Codex app-server as a LangChain model."""

    model_name: str | None = Field(default=None, alias="model")
    reasoning_effort: str | None = None
    _client: Codex | None = PrivateAttr(default=None)
    _pool: CodexClientPool | None = PrivateAttr(default=None)
    _directory: TemporaryDirectory | None = PrivateAttr(default=None)
    _effective_model_name: str = PrivateAttr(default="subscription-default")
    _effective_reasoning_effort: str = PrivateAttr(default="unspecified")
    _lock: threading.Lock = PrivateAttr(default_factory=threading.Lock)

    @property
    def _llm_type(self) -> str:
        """Return the stable LangChain model type for the app-server adapter."""

        return "codex-app-server"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        """Return model and reasoning identities with explicit default labels."""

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
        """Remove this model's working directory and close any privately held client."""

        with self._lock:
            client, directory = self._client, self._directory
            self._client = None
            self._directory = None
            try:
                if client is not None:
                    client.close()
            finally:
                if directory is not None:
                    directory.cleanup()

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Run one schema-constrained Codex turn and return a chat result.

        Serialize the conversation and bound tools without executing them.
        Reuse the locked app-server client, create an ephemeral read-only
        thread, and enforce a request deadline.

        Raises:
            ProviderUnavailableError: Client startup or authentication fails.
            CodexProviderError: A request fails, exceeds its deadline, or
                returns an invalid chat turn.
        """
        tools = kwargs.get("tools", [])
        tool_choice = kwargs.get("tool_choice")
        prompt, images = _build_prompt(messages, tools, tool_choice, stop)
        schema = _turn_schema(tools, tool_choice)
        thread_config = {"web_search": "disabled"}
        if self.reasoning_effort is not None:
            thread_config["model_reasoning_effort"] = self.reasoning_effort

        with self._lock, self._borrow_client() as client:
            if self._directory is None:
                self._directory = TemporaryDirectory(prefix="policy-codex-provider-")
            expired = threading.Event()

            def expire_request() -> None:
                """Mark the request expired and close its transport to unblock it."""

                expired.set()
                # Close the SDK transport directly; model.close() takes this invocation's lock.
                client.close()

            deadline = threading.Timer(REQUEST_TIMEOUT_SECONDS, expire_request)
            deadline.daemon = True
            discard_client = False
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
                discard_client = isinstance(error, (TransportClosedError, OSError))
                if expired.is_set():
                    raise CodexProviderError(
                        f"Codex request exceeded {REQUEST_TIMEOUT_SECONDS} seconds.",
                        provider="codex", model_id=self.model_name,
                        retryable=True,
                        diagnostics={"exception_type": "TimeoutError"},
                    ) from error
                if isinstance(error, (CodexError, OSError, TimeoutError)):
                    raise CodexProviderError(
                        "Codex app-server request failed.",
                        provider="codex", model_id=self.model_name,
                        retryable=isinstance(error, (
                            OSError, TimeoutError, TransportClosedError,
                            ServerBusyError, RetryLimitExceededError,
                        )),
                        diagnostics={"exception_type": type(error).__name__},
                    ) from error
                raise
            finally:
                deadline.cancel()
                deadline.join()
                if expired.is_set():
                    self._client = None
                elif discard_client:
                    self._client = None
                    client.close()
            if expired.is_set():
                raise CodexProviderError(
                    f"Codex request exceeded {REQUEST_TIMEOUT_SECONDS} seconds.",
                    provider="codex", model_id=self.model_name, retryable=True,
                    diagnostics={"exception_type": "TimeoutError"},
                )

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
        latency_ms = normalize_latency_ms(result.duration_ms)
        metrics = model_usage(usage, model_latency_ms=latency_ms)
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
                    **({"model_usage": metrics} if metrics is not None else {}),
                },
            )
        except CodexProviderError as error:
            raise CodexProviderError(
                str(error),
                provider="codex", model_id=self.model_name,
                usage=metrics, response_id=result.id,
            ) from error
        return ChatResult(
            generations=[ChatGeneration(message=message)],
            llm_output={
                "model_name": self._effective_model_name,
                "provider": "codex-app-server",
            },
        )

    @contextmanager
    def _borrow_client(self) -> Iterator[Codex]:
        """Return the transport to its session after this isolated turn."""
        client = self._get_client()
        try:
            yield client
        finally:
            if self._pool is not None and self._client is not None:
                self._client = None
                self._pool.release(client, self._effective_model_name, self._effective_reasoning_effort)

    def _get_client(self) -> Codex:
        """Return an authenticated client and resolve effective model settings.

        Reuse an existing client. Close and discard a partially initialized
        client on failure before propagating or normalizing the error.

        Raises:
            ProviderUnavailableError: Startup, authentication, or configured
                model discovery fails.
        """
        if self._client is not None:
            return self._client
        if self._pool is not None:
            cached = self._pool.take()
            if cached is not None:
                self._client, self._effective_model_name, self._effective_reasoning_effort = cached
                return self._client

        try:
            self._client = Codex(
                CodexConfig(
                    config_overrides=(
                        'web_search="disabled"',
                        'features.shell_tool=false',
                        'features.multi_agent=false',
                        'features.apps=false',
                    ),
                )
            )
            client = self._client
            account = client.account()
            if account.requires_openai_auth and account.account is None:
                raise ProviderUnavailableError(
                    "Codex app-server is not authenticated. Run "
                    "'codex login' and sign in with ChatGPT.",
                    provider="codex", model_id=self.model_name,
                )
            catalog = client.models()
            selected = next(
                (
                    item for item in catalog.data
                    if (
                        self.model_name in {item.id, item.model}
                        if self.model_name else item.is_default
                    )
                ),
                None,
            )
            if selected is None:
                raise ProviderUnavailableError(
                    f"Codex app-server did not report model {self.model_name!r}.",
                    provider="codex", model_id=self.model_name,
                )
            self._effective_model_name = selected.model
            effort = selected.default_reasoning_effort
            self._effective_reasoning_effort = self.reasoning_effort or getattr(
                effort, "value", str(effort),
            )
        except BaseException as error:
            client = self._client
            self._client = None
            if client is not None:
                client.close()
            if isinstance(error, (CodexError, OSError)):
                raise ProviderUnavailableError(
                    "Cannot initialize Codex app-server.",
                    provider="codex", model_id=self.model_name,
                    diagnostics={"exception_type": type(error).__name__},
                ) from error
            raise
        return client


def _build_prompt(
    messages: Sequence[BaseMessage],
    tools: Sequence[dict[str, Any]],
    tool_choice: Any,
    stop: Sequence[str] | None,
) -> tuple[str, list[ImageInput]]:
    """Build the serialized chat prompt and collect native image attachments.

    Include tools, tool choice, and stop sequences as request data; instructions
    require returned tool calls rather than app-server tool execution.
    """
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
    """Extract an image URL or construct one from supported base64 blocks.

    Return None for non-image blocks or unsupported image representations.
    Existing image URLs are returned unchanged.
    """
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
    """Build the response schema for text and configured tool calls.

    Restrict tool names to the supplied definitions and require a call when
    the tool-choice value requests one. Without tools, disallow tool calls.
    """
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
    """Convert a decoded Codex turn into a message with validated tool calls.

    Preserve usage and response metadata, decode tool arguments, and generate
    LangChain tool-call IDs.

    Raises:
        CodexProviderError: Required fields, tool names, or arguments are invalid.
    """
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
