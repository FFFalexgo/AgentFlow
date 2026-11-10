"""Shared pytest fixtures for isolation within tests/."""

from importlib.util import find_spec

import httpx
import pytest


@pytest.fixture(autouse=True)
def _block_live_provider_calls(monkeypatch):
    """Require mocked HTTP transports and prevent Codex runtime startup."""
    def forbidden(*args, **kwargs):
        pytest.fail("Live provider calls are forbidden in tests; use a fake SDK or MockTransport.", pytrace=False)

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", forbidden)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", forbidden)
    if find_spec("openai_codex") is not None:
        monkeypatch.setattr("openai_codex.client.CodexClient.start", forbidden)


@pytest.fixture(autouse=True)
def _isolate_harness_profile_registry():
    """Keep harness profile registrations private to each test."""
    from deepagents.profiles.harness import harness_profiles
    from executor.agent.deepagent.harness import _policies

    snapshot = dict(harness_profiles._HARNESS_PROFILES)
    policy_snapshot = dict(_policies)
    try:
        yield
    finally:
        harness_profiles._HARNESS_PROFILES.clear()
        harness_profiles._HARNESS_PROFILES.update(snapshot)
        _policies.clear()
        _policies.update(policy_snapshot)


@pytest.fixture
def scripted_model_provider(tmp_path, monkeypatch):
    """Resolve configured profiles with per-scope scripted models, without SDKs."""
    from langchain_core.messages import AIMessage

    from provider import ModelHandle, ModelMetadata, ModelProvider, ProviderSession
    from tests.evaluator.model_helpers import ScriptedModel

    config = tmp_path / "models.toml"
    config.write_text("""
[agents.executor]
model = "default"
[agents.executor.models.default]
provider = "bedrock"
[agents.executor.models.selected]
provider = "sagemaker"
[agents.alternate]
model = "endpoint"
[agents.alternate.models.endpoint]
provider = "sagemaker"
[agents.hook]
model = "hook-default"
[agents.hook.models.hook-default]
provider = "codex"
[agents.hook.models.hook-selected]
provider = "sagemaker"
""", encoding="utf-8")
    responses: dict[str, list[AIMessage]] = {}
    models: dict[str, list[ScriptedModel]] = {}

    def build(session, profile, spec):
        model = ScriptedModel(
            provider_name="amazon_bedrock" if spec.provider == "bedrock" else spec.provider,
            responses=list(responses[profile]),
        )
        models.setdefault(profile, []).append(model)
        session._stack.callback(model.close)
        return ModelHandle(
            model, ModelMetadata(profile=profile, model_id=spec.model_id, provider=spec.provider, parameters=spec.parameters, region=None),
        )

    monkeypatch.setattr(ProviderSession, "_build", build)
    provider = ModelProvider(
        config, model_params_defaults={"executor": "selected", "hook": "hook-selected"},
    )
    return provider, responses, models
