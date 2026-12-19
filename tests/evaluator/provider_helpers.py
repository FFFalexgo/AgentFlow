"""Attempt-owned session fake for evaluator orchestration tests."""

from contextlib import contextmanager
from types import SimpleNamespace

from provider import ModelHandle, ModelMetadata, ModelSelection


def role_provider(open_models):
    """Supply scripted role models through the centralized provider boundary."""

    @contextmanager
    def open_session():
        with open_models() as models:
            session = SimpleNamespace(
                provenance={"profiles": {}},
                default=lambda role: ModelSelection(role, "default"),
                select=lambda role, model_id, alias=None: ModelSelection(model_id, alias or "default"),
                resolve=lambda selection, *, scope: ModelHandle(
                    models.get(
                        "agent" if selection.model == "agent"
                        else "hook" if selection.model == "hook"
                        else scope.rsplit("/", 1)[-1],
                        models["agent"],
                    ),
                    ModelMetadata(alias=selection.alias, model_id="offline", provider="bedrock", parameters={}, region=None),
                ),
            )
            yield session

    return SimpleNamespace(
        models=(),
        validate=lambda selections: None,
        describe=lambda selection: ModelMetadata(alias=selection.alias, model_id="offline", provider="bedrock", parameters={}, region=None),
        open=open_session,
    )
