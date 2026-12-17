"""Load the AWS connection and model settings from `config/aws.toml` (no boto3 client is built here)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from botocore.config import Config

DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "aws.toml"


class AWSConfigurationError(ValueError):
    """The settings file cannot be read or holds an unusable value."""


@dataclass(frozen=True)
class ModelSettings:
    model_id: str
    max_tokens: int = 16000
    temperature: float | None = None


@dataclass(frozen=True)
class AWSSettings:
    model: ModelSettings
    aws_default_region: str | None = None
    bedrock_runtime_region: str | None = None
    bedrock_runtime_endpoint_url: str | None = None
    aws_ca_bundle: Path | None = None
    credential_source: str = ".env"
    connect_timeout: int = 10
    read_timeout: int = 300
    max_attempts: int = 3
    retry_mode: str = "standard"

    @property
    def effective_region(self) -> str | None:
        return self.bedrock_runtime_region or self.aws_default_region

    @property
    def bedrock_client_arguments(self) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "config": Config(
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
                retries={"max_attempts": self.max_attempts, "mode": self.retry_mode},
            )
        }
        if self.effective_region is not None:
            arguments["region_name"] = self.effective_region
        if self.bedrock_runtime_endpoint_url is not None:
            arguments["endpoint_url"] = self.bedrock_runtime_endpoint_url
        if self.aws_ca_bundle is not None:
            arguments["verify"] = str(self.aws_ca_bundle)
        return arguments

    def with_overrides(self, model_id: str | None = None, region: str | None = None) -> AWSSettings:
        """Command-line / request overrides; a region override replaces both region keys."""

        settings = self
        if model_id:
            settings = replace(settings, model=replace(settings.model, model_id=model_id))
        if region:
            settings = replace(settings, aws_default_region=region, bedrock_runtime_region=region)
        return settings

    def diagnostics(self) -> dict[str, Any]:
        """Non-secret values that are safe to print."""

        endpoint = self.bedrock_runtime_endpoint_url
        return {
            "model_id": self.model.model_id,
            "region": self.effective_region,
            "endpoint_host": urlsplit(endpoint).hostname if endpoint else None,
            "aws_ca_bundle": str(self.aws_ca_bundle) if self.aws_ca_bundle else None,
            "credential_source": self.credential_source,
        }


def load_settings(config_path: Path = DEFAULT_CONFIG) -> AWSSettings:
    """Read the TOML file; boto3 validates the region/endpoint values itself.

    Raises:
        AWSConfigurationError: the file is missing, invalid, or has no usable `[model] model_id`.
    """

    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise AWSConfigurationError(f"Cannot load AWS configuration {config_path}: {error}") from error

    aws = document.get("aws", {})
    model = document.get("model", {})
    model_id = model.get("model_id")
    if not isinstance(model_id, str) or not model_id:
        raise AWSConfigurationError(f"{config_path}: [model] model_id is required.")

    try:
        ca_bundle = aws.get("aws_ca_bundle")
        resolved_bundle = None
        if ca_bundle:
            resolved_bundle = Path(ca_bundle).expanduser()
            if not resolved_bundle.is_absolute():
                resolved_bundle = config_path.parent / resolved_bundle
            resolved_bundle = resolved_bundle.resolve()

        temperature = model.get("temperature")
        return AWSSettings(
            model=ModelSettings(
                model_id=model_id,
                max_tokens=int(model.get("max_tokens", ModelSettings.max_tokens)),
                temperature=None if temperature is None else float(temperature),
            ),
            aws_default_region=aws.get("aws_default_region"),
            bedrock_runtime_region=aws.get("bedrock_runtime_region"),
            bedrock_runtime_endpoint_url=aws.get("bedrock_runtime_endpoint_url"),
            aws_ca_bundle=resolved_bundle,
            credential_source=aws.get("credential_source", ".env"),
            connect_timeout=int(aws.get("connect_timeout", 10)),
            read_timeout=int(aws.get("read_timeout", 300)),
            max_attempts=int(aws.get("max_attempts", 3)),
            retry_mode=aws.get("retry_mode", "standard"),
        )
    except (TypeError, ValueError, OSError) as error:
        raise AWSConfigurationError(f"{config_path}: invalid setting value ({error}).") from error
