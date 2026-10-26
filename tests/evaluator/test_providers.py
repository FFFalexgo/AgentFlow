"""Offline provider setup using existing configuration and scripted client boundaries."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from threading import Barrier, get_ident
from types import SimpleNamespace

import pytest

from evaluator import ModelProvider


def test_executor_and_evaluator_import_without_openrouter():
    root = Path(__file__).resolve().parents[2]
    probe = '''
import importlib.abc
import sys

class BlockOpenRouter(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith(("provider.openrouter_provider", "langchain_openrouter", "openrouter")):
            raise AssertionError(f"Core import requires {fullname}")

sys.path.insert(0, "src")
sys.meta_path.insert(0, BlockOpenRouter())
import executor.runtime
import evaluator
'''
    result = subprocess.run([sys.executable, "-c", probe], cwd=root,
                            capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stderr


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
    assert service.provenance["request_timeout_seconds"] == 240
    assert service.provenance["provider_max_retries"] == 2
    assert service.provenance["provider_retry_scope"] == "node_when_available_else_request"
    assert service.provenance["openrouter_provider"] == {}


@pytest.mark.parametrize("agent_model", ["any/model", "another/model"])
def test_openrouter_routes_selected_models(monkeypatch, tmp_path, agent_model):
    from contextlib import nullcontext

    import provider.openrouter_provider as openrouter

    calls = []

    def create(model_name, reasoning_effort, *, provider=None):
        calls.append((model_name, provider))
        return SimpleNamespace(client=nullcontext())

    monkeypatch.setattr(openrouter, "create_openrouter_model", create)
    routing = {"only": ["Cloudflare"], "allow_fallbacks": False}
    config = tmp_path / "models.toml"
    config.write_text('''provider = "openrouter"
[agents.executor.models]
openrouter = "any/model"
[openrouter."any/model".provider]
only = ["Cloudflare"]
allow_fallbacks = false
[openrouter."unused/model".provider]
only = ["Other"]
''')
    service = ModelProvider(
        roles=("agent", "simulator", "judge"),
        config_path=config,
        model_ids={"agent": agent_model, "simulator": "any/model", "judge": "judge/model"},
    )
    with service.open():
        pass
    agent_routing = routing if agent_model == "any/model" else None
    assert calls == [(agent_model, agent_routing), ("any/model", routing), ("judge/model", None)]
    expected = {"simulator": routing}
    if agent_routing is not None:
        expected["agent"] = routing
    assert service.provenance["openrouter_provider"] == expected


def test_gemma_vertex_default_is_recorded_and_sent_for_each_role(monkeypatch, tmp_path):
    from contextlib import nullcontext

    import provider.openrouter_provider as openrouter

    calls = []

    def create(model_name, reasoning_effort, *, provider=None):
        calls.append((model_name, provider))
        return SimpleNamespace(client=nullcontext())

    monkeypatch.setattr(openrouter, "create_openrouter_model", create)
    config = tmp_path / "models.toml"
    config.write_text('provider = "openrouter"\n')
    gemma = "google/gemma-4-26b-a4b-it"
    service = ModelProvider(
        config_path=config,
        model_ids={"agent": gemma, "simulator": "anthropic/claude-sonnet-5", "judge": gemma},
    )
    routing = {"only": ["google-vertex/global"], "allow_fallbacks": False}
    assert service.provenance["openrouter_provider"] == {"agent": routing, "judge": routing}
    with service.open():
        pass
    assert calls == [(gemma, routing), ("anthropic/claude-sonnet-5", None), (gemma, routing)]


@pytest.mark.parametrize("provider", ["codex", "aws", "sagemaker"])
def test_other_services_ignore_openrouter_routing(monkeypatch, tmp_path, provider):
    if provider in {"aws", "sagemaker"}:
        import provider.aws_service as aws

        monkeypatch.setattr(aws, "load_aws_settings", lambda: aws.AWSSettings())
    config = tmp_path / "models.toml"
    config.write_text(f'''provider = "{provider}"
[agents.executor.models]
{provider} = "any/model"
[openrouter."any/model".provider]
only = ["Cloudflare"]
''')
    service = ModelProvider(roles=("agent",), config_path=config)
    assert service.openrouter_provider == {}


@pytest.mark.parametrize("routing", [
    'openrouter = []',
    'openrouter = {"any/model" = "Cloudflare"}',
    'openrouter = {"any/model" = {provider = "Cloudflare"}}',
])
def test_rejects_malformed_routing_in_provider_config(tmp_path, routing):
    config = tmp_path / "models.toml"
    config.write_text(f'''provider = "openrouter"
{routing}
[agents.executor.models]
openrouter = "any/model"
''')
    with pytest.raises(ValueError):
        ModelProvider(roles=("agent",), config_path=config)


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
