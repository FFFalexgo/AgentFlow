"""Provider-session fake: resolve model names to caller-supplied test models, with no SDKs."""

import json
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from langchain_core.language_models import BaseChatModel

from provider import (
    ModelHandle,
    ModelMetadata,
    ModelProvider,
    ModelSpec,
    ProviderSession,
)
from provider.contracts import MODEL_ROLES


@contextmanager
def model_session(
    monkeypatch: pytest.MonkeyPatch,
    model: BaseChatModel | None = None,
    *,
    hook_model: BaseChatModel | None = None,
    models: Mapping[str, BaseChatModel] | None = None,
) -> Generator[ProviderSession, None, None]:
    """Open a real ProviderSession whose model IDs return the supplied models.

    `model` backs the "agent" model and default role and, unless `hook_model`
    is given, the "hook" one. `models` maps additional model IDs to models; every
    model ID named like a provider role is also that role's default. Each resolved
    scope gets its own handle (recorder) around the same model object.
    """

    by_id: dict[str, BaseChatModel] = dict(models or {})
    if model is not None:
        by_id.setdefault("agent", model)
        by_id.setdefault("hook", hook_model if hook_model is not None else model)
    config = "".join(
        f'[models.{json.dumps(name)}]\nprovider = "bedrock"\n'
        f'[models.{json.dumps(name)}.aliases.default]\n'
        + (f'[role_defaults.{name}]\nmodel = {json.dumps(name)}\nalias = "default"\n' if name in MODEL_ROLES else "")
        for name in by_id
    )

    def build(session: ProviderSession, alias: str | None, spec: ModelSpec) -> ModelHandle:
        return ModelHandle(
            by_id[spec.model_id],
            ModelMetadata(alias=alias, model_id=spec.model_id, provider=spec.provider, parameters=spec.parameters, region=None),
        )

    monkeypatch.setattr(ProviderSession, "_build", build)
    with TemporaryDirectory() as directory:
        path = Path(directory) / "agents.toml"
        path.write_text(config, encoding="utf-8")
        with ModelProvider(path).open() as session:
            yield session
