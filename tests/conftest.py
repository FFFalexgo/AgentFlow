"""Shared pytest fixtures for test isolation."""

import pytest


@pytest.fixture(autouse=True)
def _isolate_harness_profile_registry():
    """Reset deepagents' process-global harness profile registry per test.

    `register_harness_profile` (called by builder.py/hook.py during real
    node/hook construction) merges into a module-level dict in deepagents
    that otherwise persists for the whole pytest process. Without this reset,
    a test that registers tool exclusions for a provider/model key can leak
    into unrelated later tests that happen to resolve to the same key (e.g.
    tests/evaluator/test_baseline.py's ScriptedModel), causing order-dependent
    failures.
    """
    from deepagents.profiles.harness import harness_profiles

    snapshot = dict(harness_profiles._HARNESS_PROFILES)
    try:
        yield
    finally:
        harness_profiles._HARNESS_PROFILES.clear()
        harness_profiles._HARNESS_PROFILES.update(snapshot)
