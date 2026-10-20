"""Construct a boto3 Bedrock Runtime client and LangChain chat model."""

from collections.abc import Sequence
from typing import Any

import boto3
from dotenv import load_dotenv
from langchain_aws import ChatBedrockConverse
from langchain_aws.utils import thinking_in_params
from langchain_core.runnables import Runnable

from provider.aws_service.settings import (
    DEFAULT_ENV_FILE,
    AWSSettings,
    load_aws_settings,
    load_thinking_config,
)


class _ThinkingChatBedrockConverse(ChatBedrockConverse):
    """Bedrock silently disables thinking under a forced tool_choice."""

    def bind_tools(
        self,
        tools: Sequence[Any],
        *,
        tool_choice: dict | str | None = None,
        **kwargs: Any,
    ) -> Runnable[Any, Any]:
        if thinking_in_params(self.additional_model_request_fields or {}):
            tool_choice = None
        return super().bind_tools(tools, tool_choice=tool_choice, **kwargs)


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
    """Build a ChatBedrockConverse on the shared Bedrock Runtime client."""

    if settings is None:
        settings = load_aws_settings()
    if client is None:
        client = create_bedrock_client(settings)
    model = _ThinkingChatBedrockConverse(
        model=model_id,
        client=client,
        bedrock_client=client,
        **(model_kwargs or {}),
    )
    if (model_kwargs or {}).get("reasoning_effort"):
        _apply_thinking(model)
    return model


def _apply_thinking(model: ChatBedrockConverse) -> None:
    """Fill in a thinking budget when langchain_aws has no reasoning profile.

    langchain_aws already derives the correct native field (e.g. Nova's
    reasoningConfig) for model families it has a reasoning profile for, so
    additional_model_request_fields is nonempty in that case. Only models
    without a profile leave it empty, which is when the Claude-style
    "thinking" fallback is needed; adding it on top of an already-populated
    field (e.g. Nova's reasoningConfig) is itself an invalid request.
    """

    if not (model.additional_model_request_fields or {}):
        model.additional_model_request_fields = {
            "thinking": load_thinking_config(model.model_id.lower()),
        }
