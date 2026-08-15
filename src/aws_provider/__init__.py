"""Shared AWS configuration and Bedrock construction helpers."""

from aws_provider.bedrock import create_bedrock_client
from aws_provider.settings import (
    AWSConfigurationError,
    AWSSettings,
    load_aws_settings,
    load_bedrock_model_ids,
)

__all__ = [
    "AWSConfigurationError",
    "AWSSettings",
    "create_bedrock_client",
    "load_aws_settings",
    "load_bedrock_model_ids",
]
