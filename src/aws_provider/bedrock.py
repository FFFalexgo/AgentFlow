"""Construct a boto3 Bedrock Runtime client and LangChain chat model."""

from typing import Any

import boto3
from dotenv import load_dotenv

from aws_provider.settings import (
    DEFAULT_ENV_FILE,
    AWSSettings,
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
