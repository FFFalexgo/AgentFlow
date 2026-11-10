"""Load shared AWS settings without duplicating boto3 validation."""

import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from botocore.config import Config

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_AWS_CONFIG = PROJECT_ROOT / "config" / "aws.toml"
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


class AWSConfigurationError(ValueError):
    """Raised when AWS configuration cannot be loaded."""


@dataclass(frozen=True)
class AWSSettings:
    """AWS values passed through to boto3 client construction."""

    aws_default_region: str | None = None
    bedrock_runtime_region: str | None = None
    bedrock_runtime_endpoint_url: str | None = None
    sagemaker_runtime_region: str | None = None
    sagemaker_runtime_endpoint_url: str | None = None
    aws_ca_bundle: Path | None = None
    credential_source: str = ".env"
    connect_timeout: int = 10
    read_timeout: int = 120
    max_attempts: int = 3
    retry_mode: str = "standard"

    @property
    def effective_region(self) -> str | None:
        """Return the runtime-specific region, falling back to the default."""

        return self.bedrock_runtime_region or self.aws_default_region

    @property
    def effective_sagemaker_region(self) -> str | None:
        """Return the SageMaker Runtime region, falling back to the default."""

        return self.sagemaker_runtime_region or self.aws_default_region

    @property
    def endpoint_host(self) -> str | None:
        """Return only the non-secret hostname of the runtime endpoint."""

        if self.bedrock_runtime_endpoint_url is None:
            return None
        return urlsplit(self.bedrock_runtime_endpoint_url).hostname

    @property
    def bedrock_client_arguments(self) -> dict[str, object]:
        """Return boto3 arguments for the Bedrock Runtime client."""

        arguments: dict[str, object] = {
            "config": Config(
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
                retries={
                    "max_attempts": self.max_attempts,
                    "mode": self.retry_mode,
                },
            ),
        }
        if self.effective_region is not None:
            arguments["region_name"] = self.effective_region
        if self.bedrock_runtime_endpoint_url is not None:
            arguments["endpoint_url"] = self.bedrock_runtime_endpoint_url
        if self.aws_ca_bundle is not None:
            arguments["verify"] = str(self.aws_ca_bundle)
        return arguments

    @property
    def sagemaker_client_arguments(self) -> dict[str, object]:
        """Return boto3 arguments for the SageMaker Runtime client."""

        arguments: dict[str, object] = {
            "config": Config(
                connect_timeout=self.connect_timeout,
                read_timeout=self.read_timeout,
                retries={
                    "max_attempts": self.max_attempts,
                    "mode": self.retry_mode,
                },
            ),
        }
        region = self.effective_sagemaker_region
        if region is not None:
            arguments["region_name"] = region
        if self.sagemaker_runtime_endpoint_url is not None:
            arguments["endpoint_url"] = self.sagemaker_runtime_endpoint_url
        if self.aws_ca_bundle is not None:
            arguments["verify"] = str(self.aws_ca_bundle)
        return arguments

    def sanitized_diagnostics(self) -> dict[str, object]:
        """Return non-secret settings for diagnostics."""

        return {
            "region": self.effective_region,
            "endpoint_host": self.endpoint_host,
            "aws_ca_bundle": (
                str(self.aws_ca_bundle) if self.aws_ca_bundle else None
            ),
            "credential_source": self.credential_source,
        }


def load_aws_settings(
    config_path: Path | None = DEFAULT_AWS_CONFIG,
) -> AWSSettings:
    """Read AWS values from TOML and leave validation to boto3.

    Raises:
        AWSConfigurationError: config_path is None or cannot be read.
    """

    if config_path is None:
        raise AWSConfigurationError("No AWS connection configuration was provided.")
    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise AWSConfigurationError(
            f"Cannot load AWS configuration {config_path}: {error}"
        ) from error

    values = document.get("aws", {})
    ca_bundle = values.get("aws_ca_bundle")
    resolved_ca_bundle = None
    if ca_bundle:
        resolved_ca_bundle = Path(ca_bundle).expanduser()
        if (
            not resolved_ca_bundle.is_absolute()
            and not str(ca_bundle).startswith(("/", "\\"))
        ):
            resolved_ca_bundle = config_path.parent / resolved_ca_bundle
        resolved_ca_bundle = resolved_ca_bundle.resolve()

    return AWSSettings(
        aws_default_region=values.get("aws_default_region"),
        bedrock_runtime_region=values.get("bedrock_runtime_region"),
        bedrock_runtime_endpoint_url=values.get(
            "bedrock_runtime_endpoint_url"
        ),
        sagemaker_runtime_region=values.get("sagemaker_runtime_region"),
        sagemaker_runtime_endpoint_url=values.get(
            "sagemaker_runtime_endpoint_url"
        ),
        aws_ca_bundle=resolved_ca_bundle,
        credential_source=values.get("credential_source", ".env"),
        connect_timeout=values.get("connect_timeout", 10),
        read_timeout=values.get("read_timeout", 120),
        max_attempts=values.get("max_attempts", 3),
        retry_mode=values.get("retry_mode", "standard"),
    )
