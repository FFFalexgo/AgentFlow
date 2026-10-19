"""Shared AWS configuration and Bedrock/SageMaker construction helpers."""

from provider.aws_service.bedrock import create_bedrock_client, create_bedrock_model
from provider.aws_service.model_resolver import ModelResolver, harness_profile_key
from provider.aws_service.sagemaker import (
    ChatSagemakerOpenAI,
    create_sagemaker_chat_model,
    create_sagemaker_client,
)
from provider.aws_service.settings import (
    AgentModelConfig,
    AWSConfigurationError,
    AWSSettings,
    load_agent_models,
    load_aws_settings,
    load_bedrock_model_ids,
    load_sagemaker_endpoint_names,
    select_model_params,
)

__all__ = [
    "AgentModelConfig",
    "AWSConfigurationError",
    "AWSSettings",
    "ChatSagemakerOpenAI",
    "ModelResolver",
    "create_bedrock_client",
    "create_bedrock_model",
    "create_sagemaker_chat_model",
    "create_sagemaker_client",
    "harness_profile_key",
    "load_agent_models",
    "load_aws_settings",
    "load_bedrock_model_ids",
    "load_sagemaker_endpoint_names",
    "select_model_params",
]
