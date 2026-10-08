"""Construct a boto3 Bedrock Runtime client and LangChain chat model."""

from typing import Any

import boto3
from dotenv import load_dotenv
from langchain_aws import ChatBedrockConverse

from provider.aws_service.settings import (
    DEFAULT_ENV_FILE,
    AWSSettings,
    load_aws_settings,
)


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
    return ChatBedrockConverse(
        model=model_id,
        client=client,
        bedrock_client=client,
        **(model_kwargs or {}),
    )
