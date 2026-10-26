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

    snapshot = dict(harness_profiles._HARNESS_PROFILES)
    try:
        yield
    finally:
        harness_profiles._HARNESS_PROFILES.clear()
        harness_profiles._HARNESS_PROFILES.update(snapshot)
