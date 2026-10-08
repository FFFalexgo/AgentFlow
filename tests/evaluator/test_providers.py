"""Offline provider setup using existing configuration and scripted client boundaries."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, get_ident

import pytest

from evaluator import ModelProvider


@pytest.mark.skip(
    reason="codex/openrouter provider extras are intentionally not installed"
)
@pytest.mark.parametrize("provider", ["codex", "aws", "openrouter"])
@pytest.mark.parametrize("failure", [None, "construction", "execution"])
def test_private_model_scopes_and_cleanup(monkeypatch, tmp_path, provider, failure):
    import provider.aws_service as aws
    import provider.codex_provider as codex_provider
    import langchain_aws
    import provider.openrouter_provider as openrouter_provider

    resources, models = [], []
    config = tmp_path / "models.toml"
    config.write_text('provider = "' + provider + '"\n[agents.executor.models]\ncodex = "codex-default"\naws = "aws-default"\nopenrouter = "openrouter-default"\n[agents.executor.reasoning]\ncodex = "medium"\nopenrouter = "high"\n')

    class Client:
        def __init__(self, settings):
            self.owner, self.closed = get_ident(), False
            resources.append(self)

        def close(self):
            assert get_ident() == self.owner and not self.closed
            self.closed = True

    class Model:
        def __init__(self, *, model, reasoning_effort=None, client=None, bedrock_client=None):
            if failure == "construction" and model == "second":
                raise RuntimeError("Fixture setup failure")
            assert client is bedrock_client
            self.model_id, self.reasoning, self.client = model, reasoning_effort, client
            self.owner, self.closed = get_ident(), False
            models.append(self)
            if client is None:
                resources.append(self)

        def close(self):
            assert get_ident() == self.owner and not self.closed
            self.closed = True

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            self.close()

    def openrouter_model(model_name, reasoning_effort):
        model = Model(model=model_name, reasoning_effort=reasoning_effort)
        model.client = model
        return model

    monkeypatch.setattr(aws, "load_aws_settings", lambda: aws.AWSSettings(bedrock_runtime_region="us-east-1"))
    monkeypatch.setattr(aws, "create_bedrock_client", Client)
    monkeypatch.setattr(codex_provider, "CodexAppServerChatModel", Model)
    monkeypatch.setattr(langchain_aws, "ChatBedrockConverse", Model)
    monkeypatch.setattr(openrouter_provider, "create_openrouter_model", openrouter_model)
    service = ModelProvider(roles=("solver", "critic"), model_ids={"critic": "second"}, config_path=config)
    assert not resources and not models
    assert service.provider == provider
    assert service.model_ids == {"solver": provider + "-default", "critic": "second"}
    assert service.provenance["models"] == service.model_ids
    assert service.provenance["region"] == ("us-east-1" if provider == "aws" else None)
    assert service.profile_key == ("amazon_bedrock" if provider == "aws" else provider)
    barrier = Barrier(2, timeout=10) if failure is None else None

    def use_models():
        with service.open() as roles:
            if barrier is not None:
                barrier.wait()
            assert roles["solver"].model_id == provider + "-default"
            if failure == "execution":
                raise RuntimeError("Fixture execution failure")
            return roles

    if failure:
        with pytest.raises(RuntimeError):
            use_models()
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(use_models) for _ in range(2)]
            for future in futures:
                future.result()
    assert resources and all(resource.closed for resource in resources)
    if failure is None:
        assert len({id(model) for model in models}) == 4
        if provider == "codex":
            assert all(model.reasoning == "medium" for model in models)
        elif provider == "openrouter":
            assert all(model.reasoning == "high" for model in models)
            assert service.provenance["reasoning_effort"] == "high"
        else:
            assert len(resources) == 2


@pytest.mark.parametrize("provider", ["codex", "openrouter"])
def test_provider_and_role_overrides(tmp_path, provider):
    config = tmp_path / "models.toml"
    config.write_text('provider = "aws"\n[agents.executor.models]\ncodex = "configured"\n')
    service = ModelProvider(provider, roles=("solver",), model_ids={"solver": "selected"}, reasoning_effort="high", config_path=config)
    assert service.model_ids == {"solver": "selected"}
    assert service.provenance["provider"] == provider
    assert service.provenance["reasoning_effort"] == "high"
    assert service.profile_key == provider


def test_openrouter_does_not_inherit_codex_reasoning(tmp_path):
    config = tmp_path / "models.toml"
    config.write_text('provider = "openrouter"\n[agents.executor.models]\nopenrouter = "selected"\n[agents.executor.reasoning]\ncodex = "high"\n')
    service = ModelProvider(config_path=config)
    assert service.reasoning_effort is None
    assert service.provenance["reasoning_effort"] is None


def test_sagemaker_uses_configured_endpoint_and_shared_client(monkeypatch, tmp_path):
    import provider.aws_service as aws

    config = tmp_path / "models.toml"
    config.write_text('[agents.executor]\nprovider = "sagemaker"\nendpoint_name = "configured-endpoint"\n[agents.executor.params]\nmax_tokens = 8192\n')
    clients = []

    class Client:
        def __init__(self, settings):
            self.closed = False
            clients.append(self)

        def close(self):
            self.closed = True

    monkeypatch.setattr(aws, "load_aws_settings", lambda: aws.AWSSettings(sagemaker_runtime_region="us-west-2"))
    monkeypatch.setattr(aws, "create_sagemaker_client", Client)
    monkeypatch.setattr(aws, "create_sagemaker_chat_model", lambda *, endpoint_name, client, model_kwargs: (endpoint_name, client, model_kwargs))

    service = ModelProvider("sagemaker", roles=("solver", "critic"), model_ids={"critic": "other-endpoint"}, config_path=config)
    assert service.model_ids == {"solver": "configured-endpoint", "critic": "other-endpoint"}
    assert service.model_params == {"max_tokens": 8192}
    # None lets the agent derive the harness profile key from the resolved model.
    assert service.profile_key is None
    assert service.provenance["region"] == "us-west-2"
    assert service.provenance["model_params"] == {"max_tokens": 8192}
    with service.open() as models:
        assert models == {
            "solver": ("configured-endpoint", clients[0], {"max_tokens": 8192}),
            "critic": ("other-endpoint", clients[0], {"max_tokens": 8192}),
        }
    assert len(clients) == 1 and clients[0].closed


@pytest.mark.parametrize("options", [
    {"provider": "unknown"}, {"roles": ()}, {"roles": ("same", "same")},
    {"model_ids": {"agent": " "}}, {"model_ids": {"unknown": "model"}},
])
def test_invalid_model_configuration_rejected(options):
    with pytest.raises(ValueError):
        ModelProvider(**options)
