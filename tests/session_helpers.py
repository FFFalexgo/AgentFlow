"""Provider-session fake: resolve profiles to caller-supplied test models, with no SDKs."""

from collections.abc import Generator, Mapping
from contextlib import contextmanager

import pytest
from langchain_core.language_models import BaseChatModel

from provider import (
    ModelHandle,
    ModelMetadata,
    ModelProfile,
    ModelProvider,
    ModelSpec,
    ProviderSession,
)


@contextmanager
def model_session(
    monkeypatch: pytest.MonkeyPatch,
    model: BaseChatModel | None = None,
    *,
    hook_model: BaseChatModel | None = None,
    models: Mapping[str, BaseChatModel] | None = None,
) -> Generator[ProviderSession, None, None]:
    """Open a real ProviderSession whose profiles return the supplied models.

    `model` backs the "executor" profile and, unless `hook_model` is given, the
    "hook" profile. `models` maps additional profile names to models. Each
    resolved scope gets its own handle (recorder) around the same model object.
    """

    by_profile: dict[str, BaseChatModel] = dict(models or {})
    if model is not None:
        by_profile.setdefault("executor", model)
        by_profile.setdefault("hook", hook_model if hook_model is not None else model)
    spec = ModelSpec("bedrock", "fake-model", {})
    profiles = {name: ModelProfile("fake-model", {"fake-model": spec}) for name in by_profile}

    def build(session: ProviderSession, profile: str | None, spec: ModelSpec) -> ModelHandle:
        return ModelHandle(
            by_profile[profile],
            ModelMetadata(profile=profile, model_id=spec.model_id, provider=spec.provider, parameters=spec.parameters, region=None),
        )

    monkeypatch.setattr(ProviderSession, "_build", build)
    with ModelProvider(config_path=None, profiles=profiles).open() as session:
        yield session
