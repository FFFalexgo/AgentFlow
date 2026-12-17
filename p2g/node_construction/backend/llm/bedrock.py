"""Build the Bedrock chat model used for feature extraction (credentials: repo `.env` or the boto3 chain)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import boto3
from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from dotenv import load_dotenv
from langchain_aws import ChatBedrockConverse

from llm.aws_errors import GuardedModel, aws_invocation_errors, credential_hint
from llm.aws_settings import AWSSettings

ENV_FILE = Path(__file__).resolve().parents[4] / ".env"


def load_credential_source(settings: AWSSettings) -> None:
    """Credentials: `.env` values never replace variables that are already set; a missing `.env` is fine."""

    if settings.credential_source == ".env":
        load_dotenv(ENV_FILE, override=False)


def probe_credentials(settings: AWSSettings) -> str:
    """One line for the startup log: where the credentials come from, or why they are unusable. Never raises."""

    load_credential_source(settings)
    try:
        session = boto3.Session()
        credentials = session.get_credentials()
        if credentials is None:
            raise NoCredentialsError
        credentials.get_frozen_credentials()  # refreshes SSO credentials, so an expired login shows up here
        return f"credentials: {getattr(credentials, 'method', 'unknown')}"
    except (BotoCoreError, ClientError) as error:
        hint = credential_hint(error) or type(error).__name__
        return f"WARNING credentials not usable yet ({type(error).__name__}): {hint}"


def build_model(settings: AWSSettings) -> Any:
    load_credential_source(settings)
    with aws_invocation_errors(settings.model.model_id):
        client = boto3.Session().client("bedrock-runtime", **settings.bedrock_client_arguments)
    options: dict[str, Any] = {"max_tokens": settings.model.max_tokens}
    if settings.model.temperature is not None:
        options["temperature"] = settings.model.temperature
    model = ChatBedrockConverse(model=settings.model.model_id, client=client, **options)
    return GuardedModel(model, settings.model.model_id)
