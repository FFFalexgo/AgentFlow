"""Shared AWS configuration and Bedrock/SageMaker construction helpers."""

from provider.aws_service.bedrock import create_bedrock_client, create_bedrock_model
from provider.aws_service.sagemaker import (
    ChatSagemakerOpenAI,
    create_sagemaker_chat_model,
    create_sagemaker_client,
)
from provider.aws_service.settings import (
    AWSConfigurationError,
    AWSSettings,
    load_aws_settings,
)

__all__ = [
    "AWSConfigurationError",
    "AWSSettings",
    "ChatSagemakerOpenAI",
    "create_bedrock_client",
    "create_bedrock_model",
    "create_sagemaker_chat_model",
    "create_sagemaker_client",
    "load_aws_settings",
]
