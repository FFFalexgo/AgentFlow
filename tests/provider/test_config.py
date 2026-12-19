"""Provider-neutral model TOML parsing and selection."""

import json
from pathlib import Path
import sys
import subprocess

import pytest

from provider import ModelMetadata, ModelSelection, ProviderConfigurationError
from provider.config import (
    load_provider_config,
    validate_selections,
)
from provider.contracts import thaw_json_value


CONFIG = """
[models."bedrock-default"]
provider = "bedrock"
max_tokens = 4096
thinking = { type = "enabled", budget_tokens = 512 }

[models."bedrock-default".aliases.low_thinking]

[models."bedrock-default".aliases.no_thinking]
max_tokens = 1024
unset = ["thinking"]

[models."sagemaker-endpoint"]
provider = "sagemaker"
max_tokens = 1024
[models."sagemaker-endpoint".aliases.default]

[models."openrouter-model"]
provider = "openrouter"
reasoning_effort = "high"
[models."openrouter-model".aliases.default]

[models."codex-model"]
provider = "codex"
reasoning_effort = "medium"
[models."codex-model".aliases.default]

[role_defaults.agent]
model = "bedrock-default"
alias = "low_thinking"

[role_defaults.hook]
model = "bedrock-default"
alias = "no_thinking"
"""


def write_config(tmp_path: Path, text: str = CONFIG) -> Path:
    path = tmp_path / "agents.toml"
    path.write_text(text, encoding="utf-8")
    return path


def parameters(config, model_id: str, alias: str) -> dict:
    return thaw_json_value(config.resolve(ModelSelection(model_id, alias)).parameters)


def test_loads_all_provider_kinds_and_resolves_aliases(tmp_path: Path) -> None:
    config = load_provider_config(write_config(tmp_path))

    low = config.resolve(ModelSelection("bedrock-default", "low_thinking"))
    none = config.resolve(ModelSelection("bedrock-default", "no_thinking"))

    assert (low.provider, low.model_id) == ("bedrock", "bedrock-default")
    assert (none.provider, none.model_id) == ("bedrock", "bedrock-default")
    assert config.resolve(ModelSelection("bedrock-default", "low_thinking")) is low
    assert config.resolve(ModelSelection("sagemaker-endpoint", "default")).provider == "sagemaker"
    assert config.resolve(ModelSelection("openrouter-model", "default")).provider == "openrouter"
    assert config.resolve(ModelSelection("codex-model", "default")).provider == "codex"
    validate_selections(
        config,
        [ModelSelection("bedrock-default", "low_thinking"), ModelSelection("bedrock-default", "no_thinking")],
    )


def test_alias_inherits_the_base_then_overrides_or_unsets(tmp_path: Path) -> None:
    config = load_provider_config(write_config(tmp_path))

    assert parameters(config, "bedrock-default", "low_thinking") == {
        "max_tokens": 4096, "thinking": {"type": "enabled", "budget_tokens": 512},
    }
    assert parameters(config, "bedrock-default", "no_thinking") == {"max_tokens": 1024}


def test_defaults_select_a_model_and_alias(tmp_path: Path) -> None:
    config = load_provider_config(write_config(tmp_path))

    assert config.default("agent") == ModelSelection("bedrock-default", "low_thinking")
    assert config.default("hook") == ModelSelection("bedrock-default", "no_thinking")
    with pytest.raises(ProviderConfigurationError, match="No default model configured"):
        config.default("others")


def test_select_without_an_alias_uses_the_role_default_alias(tmp_path: Path) -> None:
    config = load_provider_config(write_config(tmp_path))

    assert config.select("agent", "bedrock-default") == ModelSelection("bedrock-default", "low_thinking")
    assert config.select("hook", "bedrock-default") == ModelSelection("bedrock-default", "no_thinking")
    assert config.select("hook", "bedrock-default", "low_thinking") == ModelSelection("bedrock-default", "low_thinking")
    # The inherited alias must exist on the selected model.
    with pytest.raises(ProviderConfigurationError, match="no alias 'low_thinking'"):
        config.resolve(config.select("agent", "sagemaker-endpoint"))


def test_checked_in_defaults_resolve_without_loading_connections() -> None:
    config = load_provider_config()

    for role in ("agent", "hook", "others"):
        assert config.resolve(config.default(role)).model_id == config.default(role).model


def test_model_parameters_are_deeply_immutable_and_metadata_is_serializable(
    tmp_path: Path,
) -> None:
    config = load_provider_config(write_config(tmp_path))
    model = config.resolve(ModelSelection("bedrock-default", "low_thinking"))

    with pytest.raises(TypeError):
        model.parameters["max_tokens"] = 1  # type: ignore[index]
    with pytest.raises(TypeError):
        model.parameters["thinking"]["type"] = "disabled"  # type: ignore[index]

    metadata = ModelMetadata(
        alias="low_thinking",
        model_id=model.model_id,
        provider=model.provider,
        parameters=model.parameters,
        region=None,
    )
    serialized = json.loads(json.dumps(metadata.model_dump(mode="json")))
    assert serialized["parameters"] == {
        "max_tokens": 4096,
        "thinking": {"type": "enabled", "budget_tokens": 512},
    }


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ('unset = ["missing"]\n', "cannot unset 'missing'"),
        ('unset = ["provider"]\n', "cannot unset 'provider'"),
        ('max_tokens = 5\nunset = ["max_tokens"]\n', "both set and unset"),
        ('provider = "sagemaker"\n', "provider comes from the base"),
        ('unset = "thinking"\n', "unset must be a list"),
        ('model_id = "other"\n', "identity from its table key"),
    ],
)
def test_rejects_invalid_alias_entries(tmp_path: Path, entry: str, message: str) -> None:
    text = (
        '[models."m"]\nprovider = "bedrock"\nmax_tokens = 1\nthinking = { type = "adaptive" }\n'
        f'[models."m".aliases.a]\n{entry}'
    )
    with pytest.raises(ProviderConfigurationError, match=message):
        load_provider_config(write_config(tmp_path, text))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[role_defaults.agent]\nmodel='m'\n", "requires \\[models\\] tables"),
        ("[models]\nm = 1\n", "must be a TOML table"),
        ("[models.m]\nprovider='bedrock'\naliases = 1\n", "aliases must be one"),
        ("[models.m]\nprovider='bedrock'\n[models.m.aliases]\na = 1\n", "aliases must be one"),
        ("[models.m]\nprovider='bedrock'\n[role_defaults.agent]\nmodel='x'\nalias='a'\n", "Unknown model 'x'"),
        (
            "[models.m]\nprovider='bedrock'\n[role_defaults.agent]\nmodel='m'\nalias='x'\n",
            "no alias 'x'",
        ),
        (
            "[models.m]\nprovider='bedrock'\n[models.m.aliases.a]\n[role_defaults.agent]\nmodel='m'\n",
            "alias must be a nonempty string",
        ),
        (
            "[models.m]\nprovider='bedrock'\n[role_defaults.agent]\nmodel='m'\nextra=1\n",
            "only model and alias",
        ),
        ("[models.m]\nprovider='bedrock'\n[role_defaults.agent]\nalias='x'\n", "model must be a nonempty string"),
        ("[models.m]\nprovider='bedrock'\n[models.m.aliases.a]\n[role_defaults.executor]\nmodel='m'\nalias='a'\n", "role must be one of"),
        ("[models.m]\nprovider='unknown'\n", "provider must be one of"),
        ("[models.m]\nmax_tokens=1\n", "provider must be one of"),
        ("[models.m]\nprovider='sagemaker'\nendpoint_name='other'\n", "identity from its table key"),
        ("[models.m]\nprovider='openrouter'\nmax_tokens=10\n", "unsupported openrouter parameters"),
        ("[models.m]\nprovider='bedrock'\napi_key='should-not-be-here'\n", "invalid parameters"),
    ],
)
def test_rejects_invalid_model_configuration(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ProviderConfigurationError, match=message):
        load_provider_config(write_config(tmp_path, text))


@pytest.mark.parametrize(
    "selection",
    [ModelSelection("missing", "a"), ModelSelection("bedrock-default", "missing")],
)
def test_rejects_unknown_model_or_alias(
    tmp_path: Path,
    selection: ModelSelection,
) -> None:
    config = load_provider_config(write_config(tmp_path))

    with pytest.raises(ProviderConfigurationError):
        config.resolve(selection)


def test_does_not_read_unused_aws_settings_or_require_provider_credentials(
    tmp_path: Path,
) -> None:
    config = load_provider_config(
        write_config(
            tmp_path,
            """
[models."openrouter-model"]
provider = "openrouter"
reasoning_effort = "high"
[models."openrouter-model".aliases.default]
""",
        ),
    )

    assert config.resolve(ModelSelection("openrouter-model", "default")).provider == "openrouter"


def test_configuration_import_and_validation_do_not_import_provider_sdks(
    tmp_path: Path,
) -> None:
    root = Path(__file__).resolve().parents[2]
    script = """
import importlib.abc
import sys

class BlockProviderSDKs(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.startswith((
            "provider.aws_service", "provider.codex_provider",
            "provider.openrouter_provider", "boto3", "botocore",
            "langchain_aws", "langchain_openrouter", "openai_codex",
        )):
            raise AssertionError(f"Configuration imported {fullname}")

sys.path.insert(0, "src")
sys.meta_path.insert(0, BlockProviderSDKs())
from provider.config import load_provider_config
load_provider_config(sys.argv[1])
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(write_config(tmp_path))],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=45,
    )

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    ("model_id", "alias"),
    [("", "a"), (" ", "a"), ("model", ""), ("model", " "), ("model", None)],
)
def test_model_selection_requires_nonempty_identities(
    model_id: str,
    alias: str | None,
) -> None:
    with pytest.raises(ValueError):
        ModelSelection(model_id, alias)
