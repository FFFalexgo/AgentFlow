"""Shared pytest fixtures for isolation within tests/."""

import itertools
from datetime import datetime, timedelta, timezone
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
def ticking_clock(monkeypatch):
    """Give each executor workspace in a shared store a distinct, deterministic second."""
    import executor.workspace.workspace as workspace_module

    ticks = itertools.count()

    class TickingClock:
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 9, 7, 12, 0, 0, tzinfo=timezone.utc) + timedelta(seconds=next(ticks))

    monkeypatch.setattr(workspace_module, "datetime", TickingClock)


@pytest.fixture
def scripted_model_provider(tmp_path, monkeypatch):
    """Resolve configured models with per-scope scripted models keyed by model ID, without SDKs."""
    from langchain_core.messages import AIMessage

    from provider import ModelHandle, ModelMetadata, ModelProvider, ProviderSession
    from tests.evaluator.model_helpers import ScriptedModel

    config = tmp_path / "models.toml"
    config.write_text("""
[models.default]
provider = "bedrock"
[models.default.aliases.fast]
[models.selected]
provider = "sagemaker"
[models.selected.aliases.fast]
[models.endpoint]
provider = "sagemaker"
[models.endpoint.aliases.fast]
[models.hook-default]
provider = "codex"
[models.hook-default.aliases.fast]
[models.hook-selected]
provider = "sagemaker"
[models.hook-selected.aliases.fast]

[role_defaults.agent]
model = "selected"
alias = "fast"
[role_defaults.hook]
model = "hook-selected"
alias = "fast"
""", encoding="utf-8")
    responses: dict[str, list[AIMessage]] = {}
    models: dict[str, list[ScriptedModel]] = {}

    def build(session, alias, spec):
        model = ScriptedModel(
            provider_name="amazon_bedrock" if spec.provider == "bedrock" else spec.provider,
            responses=list(responses[spec.model_id]),
        )
        models.setdefault(spec.model_id, []).append(model)
        session._stack.callback(model.close)
        return ModelHandle(
            model, ModelMetadata(alias=alias, model_id=spec.model_id, provider=spec.provider, parameters=spec.parameters, region=None),
        )

    monkeypatch.setattr(ProviderSession, "_build", build)
    provider = ModelProvider(config)
    return provider, responses, models
