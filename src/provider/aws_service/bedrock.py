"""Construct a boto3 Bedrock Runtime client and LangChain chat model."""

from collections.abc import Generator
from typing import Any

import boto3
from dotenv import load_dotenv
from langchain_aws import ChatBedrockConverse
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGenerationChunk, ChatResult

from provider.aws_service.errors import aws_invocation_errors
from provider.aws_service.settings import (
    DEFAULT_ENV_FILE,
    AWSSettings,
    load_aws_settings,
)
from provider.usage import model_usage, normalize_latency_ms


class ProviderChatBedrockConverse(ChatBedrockConverse):
    """Keep LangChain behavior while normalizing AWS request/stream failures.

    When downgrade_any_tool_choice is set, any forced tool_choice ("any" or a
    named tool) is sent as "auto".
    """

    downgrade_any_tool_choice: bool = False

    def _resolve_tool_choice(self, tool_choice: Any) -> Any:
        if self.downgrade_any_tool_choice and tool_choice and tool_choice not in ("auto", "none"):
            tool_choice = "auto"
        return super()._resolve_tool_choice(tool_choice)

    def _generate(self, *args: Any, **kwargs: Any) -> ChatResult:
        """Generate a chat result while translating AWS SDK failures."""

        with aws_invocation_errors("bedrock", self.model_id):
            result = super()._generate(*args, **kwargs)
        for generation in result.generations:
            _normalize_usage(generation.message)
        return result

    def _stream(self, *args: Any, **kwargs: Any) -> Generator[ChatGenerationChunk, None, None]:
        """Yield chat chunks and translate SDK failures during iteration."""

        with aws_invocation_errors("bedrock", self.model_id):
            for chunk in super()._stream(*args, **kwargs):
                _normalize_usage(chunk.message)
                yield chunk


def _normalize_usage(message: BaseMessage) -> None:
    """Publish canonical usage on complete messages or the usage-bearing chunk.

    Malformed metrics must not fail a response the model already produced. The
    bad part is omitted and named in `response_metadata["model_usage_error"]`,
    which is saved with the message.
    """

    if not isinstance(message, AIMessage):
        return
    errors: list[str] = []
    latency = None
    try:
        metrics = message.response_metadata.get("metrics")
        if metrics is not None:
            if not isinstance(metrics, dict):
                raise ValueError("Invalid Bedrock response metrics.")
            latency = normalize_latency_ms(metrics.get("latencyMs"))
    except ValueError as error:
        errors.append(f"latencyMs: {error}")
    try:
        usage = model_usage(message.usage_metadata, model_latency_ms=latency)
    except ValueError as error:
        errors.append(f"usage: {error}")
        usage = model_usage(None, model_latency_ms=latency)
    if usage is not None:
        message.response_metadata["model_usage"] = usage
    if errors:
        message.response_metadata["model_usage_error"] = "; ".join(errors)


def create_bedrock_client(
    settings: AWSSettings,
    *,
    session: Any | None = None,
) -> Any:
    """Create the shared Bedrock Runtime client."""

    if session is None:
        load_dotenv(DEFAULT_ENV_FILE, override=False)
        session = boto3.Session()
    return session.client(
        "bedrock-runtime",
        **settings.bedrock_client_arguments,
    )


def create_bedrock_model(
    *,
    model_id: str,
    settings: AWSSettings | None = None,
    client: Any | None = None,
    model_kwargs: dict[str, Any] | None = None,
) -> ChatBedrockConverse:
    """Build a ChatBedrockConverse on the shared Bedrock Runtime client.

    A configured Claude "thinking" value is passed as an
    additional_model_request_fields entry at construction time, because
    langchain_aws decides there whether the model still accepts a forced
    tool_choice while thinking is enabled. Setting it after construction
    hides thinking from that check: models that silently drop thinking under
    tool_choice="any" keep the forced choice, and models that accept both
    lose it. An omitted value sends the model default.

    `any_tool_choice_with_thinking` (default false) says whether the model accepts a
    forced tool_choice while thinking; when it is false, "any" or a named tool is
    sent as "auto".
    """

    if client is None:
        if settings is None:
            settings = load_aws_settings()
        client = create_bedrock_client(settings)
    kwargs = dict(model_kwargs or {})
    thinking = kwargs.pop("thinking", None)
    accepts_any = kwargs.pop("any_tool_choice_with_thinking", False)
    if thinking is not None:
        kwargs["additional_model_request_fields"] = {
            **kwargs.get("additional_model_request_fields", {}),
            "thinking": thinking,
        }
    return ProviderChatBedrockConverse(
        model=model_id,
        client=client,
        bedrock_client=client,
        downgrade_any_tool_choice=thinking is not None and not accepts_any,
        **kwargs,
    )
