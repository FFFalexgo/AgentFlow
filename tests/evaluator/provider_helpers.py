"""Attempt-owned session fake for evaluator orchestration tests."""

from contextlib import contextmanager
from types import SimpleNamespace

from provider import ModelHandle, ModelMetadata


def role_provider(open_models):
    """Supply scripted role models through the centralized provider boundary."""

    @contextmanager
    def open_session():
        with open_models() as models:
            session = SimpleNamespace(
                provenance={"profiles": {}},
                resolve=lambda selection, *, scope: ModelHandle(
                    models[
                        "agent" if selection.profile == "executor"
                        else "hook" if selection.profile == "hook"
                        else scope.rsplit("/", 1)[-1]
                    ],
                    ModelMetadata(profile=selection.profile, model_id="offline", provider="bedrock", parameters={}, region=None),
                ),
            )
            yield session

    return SimpleNamespace(
        profiles=(),
        validate=lambda selections: None,
        describe=lambda selection: ModelMetadata(profile=selection.profile, model_id="offline", provider="bedrock", parameters={}, region=None),
        open=open_session,
    )
