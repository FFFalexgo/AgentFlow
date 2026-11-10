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
[agents.executor]
model = "bedrock-default"

[agents.executor.models."bedrock-default"]
provider = "bedrock"
max_tokens = 4096
thinking = { type = "enabled", budget_tokens = 512 }

[agents.executor.models."sagemaker-endpoint"]
provider = "sagemaker"
max_tokens = 1024

[agents.openrouter]
model = "openrouter-model"

[agents.openrouter.models."openrouter-model"]
provider = "openrouter"
reasoning_effort = "high"

[agents.codex]
model = "codex-model"

[agents.codex.models."codex-model"]
provider = "codex"
reasoning_effort = "medium"
"""


def write_config(tmp_path: Path, text: str = CONFIG) -> Path:
    path = tmp_path / "agents.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_all_provider_kinds_and_resolves_default_and_override(
    tmp_path: Path,
) -> None:
    config = load_provider_config(write_config(tmp_path))

    default = config.resolve(ModelSelection("executor"))
    override = config.resolve(ModelSelection("executor", "sagemaker-endpoint"))

    assert (default.provider, default.model_id) == ("bedrock", "bedrock-default")
    assert (override.provider, override.model_id) == (
        "sagemaker",
        "sagemaker-endpoint",
    )
    assert config.resolve(ModelSelection("executor")) is default
    assert config.resolve(ModelSelection("openrouter")).provider == "openrouter"
    assert config.resolve(ModelSelection("codex")).provider == "codex"
    validate_selections(
        config,
        [
            ModelSelection("executor"),
            ModelSelection("executor", "sagemaker-endpoint"),
        ],
    )


def test_checked_in_executor_default_resolves_without_loading_connections() -> None:
    config = load_provider_config()

    assert config.resolve(ModelSelection("executor")).model_id == (
        config.profiles["executor"].default_model
    )


def test_model_parameters_are_deeply_immutable_and_metadata_is_serializable(
    tmp_path: Path,
) -> None:
    config = load_provider_config(write_config(tmp_path))
    model = config.resolve(ModelSelection("executor"))

    with pytest.raises(TypeError):
        model.parameters["max_tokens"] = 1  # type: ignore[index]
    with pytest.raises(TypeError):
        model.parameters["thinking"]["type"] = "disabled"  # type: ignore[index]

    metadata = ModelMetadata(
        profile="executor",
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


LAYERED = """
[models."base-model"]
provider = "bedrock"
max_tokens = 4096
reasoning_effort = "high"
thinking = { type = "enabled", budget_tokens = 512 }

[agents.executor]
model = "base-model"
[agents.executor.models."base-model"]

[agents.hook]
model = "base-model"
[agents.hook.models."base-model"]
max_tokens = 1024
unset = ["thinking"]
"""


def parameters(config, profile: str, model_id: str = "base-model") -> dict:
    return thaw_json_value(config.resolve(ModelSelection(profile, model_id)).parameters)


def test_profile_entries_inherit_the_base_then_override_or_unset(tmp_path: Path) -> None:
    config = load_provider_config(write_config(tmp_path, LAYERED))

    assert parameters(config, "executor") == {
        "max_tokens": 4096, "reasoning_effort": "high",
        "thinking": {"type": "enabled", "budget_tokens": 512},
    }
    assert parameters(config, "hook") == {"max_tokens": 1024, "reasoning_effort": "high"}
    assert config.resolve(ModelSelection("hook")).provider == "bedrock"


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        ('unset = ["missing"]\n', "cannot unset 'missing'"),
        ('unset = ["provider"]\n', "cannot unset 'provider'"),
        ('max_tokens = 5\nunset = ["max_tokens"]\n', "both set and unset"),
        ('provider = "sagemaker"\n', "provider cannot differ"),
        ('unset = "thinking"\n', "unset must be a list"),
        ('model_id = "other"\n', "identity from its table key"),
    ],
)
def test_rejects_invalid_layered_entries(tmp_path: Path, entry: str, message: str) -> None:
    text = (
        '[models."m"]\nprovider = "bedrock"\nmax_tokens = 1\nthinking = { type = "adaptive" }\n'
        f'[agents.executor]\nmodel = "m"\n[agents.executor.models."m"]\n{entry}'
    )
    with pytest.raises(ProviderConfigurationError, match=message):
        load_provider_config(write_config(tmp_path, text))


def test_an_entry_without_a_base_must_be_complete(tmp_path: Path) -> None:
    unset = '[agents.executor]\nmodel = "m"\n[agents.executor.models."m"]\nprovider = "bedrock"\nunset = ["x"]\n'
    with pytest.raises(ProviderConfigurationError, match="needs a base definition"):
        load_provider_config(write_config(tmp_path, unset))
    no_provider = '[agents.executor]\nmodel = "m"\n[agents.executor.models."m"]\nmax_tokens = 1\n'
    with pytest.raises(ProviderConfigurationError, match="provider must be one of"):
        load_provider_config(write_config(tmp_path, no_provider))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[agents.executor]\nmodel='m'\n[agents.executor.models.m]\nprovider='bedrock'\n[models]\nm = 1\n", "one table per model"),
    ],
)
def test_rejects_malformed_base_models_table(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(ProviderConfigurationError, match=message):
        load_provider_config(write_config(tmp_path, text))


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[agents.executor]\nmodel='missing'\n", "requires a nonempty models table"),
        (
            '[agents.executor]\nmodel="m"\n'
            '[agents.executor.models.m]\nprovider="unknown"\n',
            "provider must be one of",
        ),
        (
            '[agents.executor]\nmodel="m"\n'
            '[agents.executor.models.m]\nprovider="sagemaker"\n'
            'endpoint_name="other"\n',
            "identity from its table key",
        ),
        (
            '[agents.executor]\nmodel="m"\n'
            '[agents.executor.models.m]\nprovider="openrouter"\nmax_tokens=10\n',
            "unsupported openrouter parameters",
        ),
        (
            '[agents.executor]\nmodel="m"\n'
            '[agents.executor.models.m]\nprovider="bedrock"\n'
            'api_key="should-not-be-here"\n',
            "invalid parameters",
        ),
    ],
)
def test_rejects_invalid_profile_or_model_configuration(
    tmp_path: Path,
    text: str,
    message: str,
) -> None:
    with pytest.raises(ProviderConfigurationError, match=message):
        load_provider_config(write_config(tmp_path, text))


@pytest.mark.parametrize(
    "selection",
    [ModelSelection("missing"), ModelSelection("executor", "missing")],
)
def test_rejects_unknown_profile_or_model(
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
[agents.only_openrouter]
model = "openrouter-model"
[agents.only_openrouter.models."openrouter-model"]
provider = "openrouter"
reasoning_effort = "high"
""",
        ),
    )

    assert config.resolve(ModelSelection("only_openrouter")).provider == "openrouter"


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
    ("profile", "model_id"),
    [("", None), (" ", None), ("executor", "")],
)
def test_model_selection_requires_nonempty_identities(
    profile: str,
    model_id: str | None,
) -> None:
    with pytest.raises(ValueError):
        ModelSelection(profile, model_id)
