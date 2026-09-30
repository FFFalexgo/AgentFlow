from pathlib import Path

import pytest

from aws_service.settings import (
    AWSConfigurationError,
    AWSSettings,
    DEFAULT_AGENT_CONFIG,
    load_aws_settings,
    load_bedrock_model_ids,
    load_sagemaker_endpoint_names,
)


def test_checked_in_configuration_has_requested_defaults() -> None:
    settings = load_aws_settings()

    # config/aws.toml sets no aws_ca_bundle; it stays at its None default.
    assert settings == AWSSettings(
        aws_default_region="us-east-1",
        bedrock_runtime_region="us-east-1",
        bedrock_runtime_endpoint_url=(
            "https://bedrock-runtime.us-east-1.amazonaws.com"
        ),
        sagemaker_runtime_region="us-east-1",
        aws_ca_bundle=ca_bundle,
        credential_source=".env",
        connect_timeout=10,
        read_timeout=120,
        max_attempts=3,
        retry_mode="standard",
    )


def test_loads_checked_in_bedrock_model_ids() -> None:
    assert load_bedrock_model_ids() == {
        "executor": "global.anthropic.claude-sonnet-5",
        "hook": "global.anthropic.claude-sonnet-5",
    }
    assert DEFAULT_AGENT_CONFIG.name == "agents.toml"


def test_loads_bedrock_model_ids_by_agent(tmp_path: Path) -> None:
    config_path = tmp_path / "agents.toml"
    config_path.write_text(
        """
[agents.executor]
model_id = "executor-model"

[agents.validator]
model_id = "validator-model"
""".lstrip(),
        encoding="utf-8",
    )

    assert load_bedrock_model_ids(config_path) == {
        "executor": "executor-model",
        "validator": "validator-model",
    }


def test_reports_invalid_bedrock_model_configuration(tmp_path: Path) -> None:
    config_path = tmp_path / "agents.toml"
    config_path.write_text("[models]\n", encoding="utf-8")

    with pytest.raises(AWSConfigurationError, match="Cannot load Bedrock"):
        load_bedrock_model_ids(config_path)


def test_loads_checked_in_sagemaker_endpoint_names() -> None:
    # The pii endpoint is recreated daily, so assert structure, not the
    # volatile endpoint value.
    endpoints = load_sagemaker_endpoint_names()
    assert set(endpoints) == {"executor", "hook", "pii"}
    assert endpoints["executor"] is None
    assert endpoints["hook"] is None
    assert isinstance(endpoints["pii"], str)
    assert endpoints["pii"].startswith("qwen-vllm-endpoint-")


def test_loads_sagemaker_endpoint_names_by_agent(tmp_path: Path) -> None:
    config_path = tmp_path / "agents.toml"
    config_path.write_text(
        """
[agents.qwen_vision]
endpoint_name = "qwen-endpoint"

[agents.executor]
model_id = "executor-model"
""".lstrip(),
        encoding="utf-8",
    )

    assert load_sagemaker_endpoint_names(config_path) == {
        "qwen_vision": "qwen-endpoint",
        "executor": None,
    }


def test_reports_invalid_sagemaker_endpoint_configuration(tmp_path: Path) -> None:
    config_path = tmp_path / "agents.toml"
    config_path.write_text("[models]\n", encoding="utf-8")

    with pytest.raises(AWSConfigurationError, match="Cannot load SageMaker"):
        load_sagemaker_endpoint_names(config_path)


def test_loads_values_without_prevalidating_them(tmp_path: Path) -> None:
    config_path = tmp_path / "aws.toml"
    config_path.write_text(
        """
[aws]
aws_default_region = "not-checked"
bedrock_runtime_endpoint_url = "not-checked"
aws_ca_bundle = "missing.pem"
connect_timeout = 7
read_timeout = 45
max_attempts = 5
retry_mode = "adaptive"
""".lstrip(),
        encoding="utf-8",
    )

    settings = load_aws_settings(config_path)

    assert settings.effective_region == "not-checked"
    assert settings.bedrock_runtime_endpoint_url == "not-checked"
    assert settings.aws_ca_bundle == tmp_path / "missing.pem"
    assert settings.connect_timeout == 7
    assert settings.read_timeout == 45
    assert settings.max_attempts == 5
    assert settings.retry_mode == "adaptive"


def test_all_settings_may_be_deferred_to_boto3(tmp_path: Path) -> None:
    config_path = tmp_path / "aws.toml"
    config_path.write_text("[aws]\n", encoding="utf-8")

    assert load_aws_settings(config_path) == AWSSettings()


def test_builds_bedrock_client_arguments() -> None:
    settings = AWSSettings(
        aws_default_region="us-east-1",
        bedrock_runtime_endpoint_url="https://runtime.example.test",
        aws_ca_bundle=Path("ca.pem"),
        connect_timeout=7,
        read_timeout=45,
        max_attempts=5,
        retry_mode="adaptive",
    )

    arguments = settings.bedrock_client_arguments

    assert arguments["region_name"] == "us-east-1"
    assert arguments["endpoint_url"] == "https://runtime.example.test"
    assert arguments["verify"] == "ca.pem"
    assert arguments["config"].connect_timeout == 7
    assert arguments["config"].read_timeout == 45
    assert arguments["config"].retries == {
        "max_attempts": 5,
        "mode": "adaptive",
    }


def test_builds_sagemaker_client_arguments() -> None:
    settings = AWSSettings(
        aws_default_region="us-east-1",
        sagemaker_runtime_endpoint_url="https://runtime.example.test",
        aws_ca_bundle=Path("ca.pem"),
        connect_timeout=7,
        read_timeout=45,
        max_attempts=5,
        retry_mode="adaptive",
    )

    arguments = settings.sagemaker_client_arguments

    assert arguments["region_name"] == "us-east-1"
    assert arguments["endpoint_url"] == "https://runtime.example.test"
    assert arguments["verify"] == "ca.pem"
    assert arguments["config"].connect_timeout == 7
    assert arguments["config"].read_timeout == 45
    assert arguments["config"].retries == {
        "max_attempts": 5,
        "mode": "adaptive",
    }


def test_sagemaker_client_arguments_falls_back_to_default_region() -> None:
    settings = AWSSettings(aws_default_region="us-east-1")

    assert settings.sagemaker_client_arguments["region_name"] == "us-east-1"


def test_reports_file_and_toml_loading_errors(tmp_path: Path) -> None:
    with pytest.raises(AWSConfigurationError, match="Cannot load"):
        load_aws_settings(tmp_path / "missing.toml")

    invalid = tmp_path / "invalid.toml"
    invalid.write_text("[aws", encoding="utf-8")
    with pytest.raises(AWSConfigurationError, match="Cannot load"):
        load_aws_settings(invalid)


def test_diagnostics_contain_only_non_secret_settings() -> None:
    settings = AWSSettings(
        aws_default_region="us-east-1",
        bedrock_runtime_endpoint_url=(
            "https://bedrock-runtime.us-east-1.amazonaws.com"
        ),
    )

    assert settings.sanitized_diagnostics() == {
        "region": "us-east-1",
        "endpoint_host": "bedrock-runtime.us-east-1.amazonaws.com",
        "aws_ca_bundle": None,
        "credential_source": ".env",
    }
