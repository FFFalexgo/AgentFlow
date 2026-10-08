"""Resolve agent model keys to LangChain chat models with shared clients."""

from collections.abc import Mapping
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from provider.aws_service.bedrock import create_bedrock_client, create_bedrock_model
from provider.aws_service.sagemaker import create_sagemaker_chat_model, create_sagemaker_client
from provider.aws_service.settings import AgentModelConfig, AWSConfigurationError, AWSSettings


def harness_profile_key(model: BaseChatModel) -> str:
    """Return the deepagents harness-profile key matching a model's provider.

    Mirrors deepagents' own provider derivation (`_get_ls_params()["ls_provider"]`)
    so a `HarnessProfile` registered under this key is applied to `model`,
    regardless of whether it is a Bedrock or SageMaker model. Falls back to
    the model's class name when the provider cannot be determined.
    """
    try:
        ls_params = model._get_ls_params()
    except (AttributeError, TypeError, NotImplementedError):
        return type(model).__name__
    provider = ls_params.get("ls_provider") if isinstance(ls_params, Mapping) else None
    return provider if isinstance(provider, str) and provider else type(model).__name__


class ModelResolver:
    """Build chat models by agent key, sharing one client per provider.

    Provider dispatch happens only here. Clients are created lazily on first
    use for their provider and reused, and each resolved model is cached by
    key so repeated resolution returns the same instance.
    """

    def __init__(
        self,
        configs: dict[str, AgentModelConfig],
        settings: AWSSettings,
        *,
        bedrock_client: Any | None = None,
        sagemaker_client: Any | None = None,
    ) -> None:
        self._configs = configs
        self._settings = settings
        self._bedrock_client = bedrock_client
        self._sagemaker_client = sagemaker_client
        self._models: dict[str, tuple[BaseChatModel, str]] = {}

    def resolve(self, key: str) -> tuple[BaseChatModel, str]:
        """Return the model and its identifier for one agent key.
        cache prevents repeated creation of the same model instance."""

        # Return the cached model if it has already been resolved.
        if key in self._models:
            return self._models[key]
        # Look up the agent model configuration for the given key.
        try:
            config = self._configs[key]
        except KeyError as error:
            raise AWSConfigurationError(
                f"No model configured for agent {key!r}."
            ) from error
        if config.provider == "bedrock":
            model: BaseChatModel = create_bedrock_model(
                model_id=config.model_id,
                client=self._bedrock(),
                model_kwargs=config.params,
            )
            identifier = config.model_id
        # there is type check in settings.py for the provider, so we can safely assume it's either 'bedrock' or 'sagemaker'
        else:
            model = create_sagemaker_chat_model(
                endpoint_name=config.endpoint_name,
                client=self._sagemaker(),
                model_kwargs=config.params,
            )
            identifier = config.endpoint_name
        assert identifier is not None  # guaranteed by load_agent_models
        self._models[key] = (model, identifier)
        return self._models[key]

    def _bedrock(self) -> Any:
        if self._bedrock_client is None:
            self._bedrock_client = create_bedrock_client(self._settings)
        return self._bedrock_client

    def _sagemaker(self) -> Any:
        if self._sagemaker_client is None:
            self._sagemaker_client = create_sagemaker_client(self._settings)
        return self._sagemaker_client
