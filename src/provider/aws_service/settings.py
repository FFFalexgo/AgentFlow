"""Load shared AWS settings without duplicating boto3 validation."""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from botocore.config import Config

AGENT_PROVIDERS = ("bedrock", "sagemaker")

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_AWS_CONFIG = PROJECT_ROOT / "config" / "aws.toml"
DEFAULT_AGENT_CONFIG = PROJECT_ROOT / "config" / "agents.toml"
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
    config_path: Path = DEFAULT_AWS_CONFIG,
) -> AWSSettings:
    """Read AWS values from TOML and leave validation to boto3."""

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


def load_bedrock_model_ids(
    config_path: Path = DEFAULT_AGENT_CONFIG,
) -> dict[str, str | None]:
    """Load Bedrock model IDs keyed by agent name."""

    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
        return {
            agent: values.get("model_id")
            for agent, values in document["agents"].items()
        }
    except (
        AttributeError,
        KeyError,
        OSError,
        UnicodeError,
        tomllib.TOMLDecodeError,
    ) as error:
        raise AWSConfigurationError(
            f"Cannot load Bedrock model configuration {config_path}: {error}"
        ) from error


def load_sagemaker_endpoint_names(
    config_path: Path = DEFAULT_AGENT_CONFIG,
) -> dict[str, str | None]:
    """Load SageMaker endpoint names keyed by agent name."""

    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
        return {
            agent: values.get("endpoint_name")
            for agent, values in document["agents"].items()
        }
    except (
        AttributeError,
        KeyError,
        OSError,
        UnicodeError,
        tomllib.TOMLDecodeError,
    ) as error:
        raise AWSConfigurationError(
            f"Cannot load SageMaker endpoint configuration {config_path}: {error}"
        ) from error


def load_thinking_config(
    model_id: str | None = None,
    config_path: Path = DEFAULT_AGENT_CONFIG,
) -> dict[str, dict[str, object]]:
    """Load the [thinking_config] table, keyed by model-id substring.

    Bedrock rejects the wrong thinking-field shape outright, and it differs
    by model family, so each key (other than "default") is matched as a
    lowercase substring of the target model_id.
    """

    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
        config = document["thinking_config"]
        for family, fallback in config.items():
            if family != "default" and family in model_id:
                return dict(fallback)
        return dict(config["default"])
    except (
        KeyError,
        OSError,
        UnicodeError,
        tomllib.TOMLDecodeError,
    ) as error:
        raise AWSConfigurationError(
            f"Cannot load thinking config {config_path}: {error}"
        ) from error


def select_model_params(
    params: dict[str, object], model_id: str
) -> dict[str, object]:
    """Pick the [agents.<name>.params.<family>] table matching model_id.

    Mirrors load_thinking_config's family-substring matching so one agent's
    inference settings (e.g. reasoning_effort, max_tokens) can vary by model
    family without a separate agent entry per model. A flat params table
    (no sub-tables) is used as-is for backward compatibility.
    """

    if not params or not all(isinstance(value, dict) for value in params.values()):
        return dict(params)
    name = model_id.lower()
    for family, settings in params.items():
        if family != "default" and family in name:
            return dict(settings)
    return dict(params.get("default", {}))


@dataclass(frozen=True)
class AgentModelConfig:
    """One agent's provider, model identity, and inference parameters."""

    provider: str
    model_id: str | None = None
    endpoint_name: str | None = None
    params: dict[str, object] = field(default_factory=dict)


def load_agent_models(
    config_path: Path = DEFAULT_AGENT_CONFIG,
) -> dict[str, AgentModelConfig]:
    """Load per-agent model configuration keyed by agent name.

    Only [agents.<name>] tables that declare a `provider` are returned; other
    tables (for example [tracking]) are skipped. Each entry requires a
    model_id for the bedrock provider or an endpoint_name for the sagemaker
    provider, and an optional [agents.<name>.params] table of inference
    settings, which may be split into per-model-family sub-tables (see
    select_model_params).
    """

    try:
        document = tomllib.loads(config_path.read_text(encoding="utf-8"))
        agents = document["agents"]
    except (KeyError, OSError, UnicodeError, tomllib.TOMLDecodeError) as error:
        raise AWSConfigurationError(
            f"Cannot load agent model configuration {config_path}: {error}"
        ) from error

    configs: dict[str, AgentModelConfig] = {}
    for name, values in agents.items():
        provider = values.get("provider")
        if provider is None:
            continue
        if provider not in AGENT_PROVIDERS:
            raise AWSConfigurationError(
                f"Agent {name!r} provider must be one of {AGENT_PROVIDERS}."
            )
        params = values.get("params", {})
        if not isinstance(params, dict):
            raise AWSConfigurationError(
                f"Agent {name!r} params must be a table."
            )
        model_id = values.get("model_id")
        endpoint_name = values.get("endpoint_name")
        if provider == "bedrock":
            if not isinstance(model_id, str) or not model_id.strip():
                raise AWSConfigurationError(
                    f"Agent {name!r} (bedrock) requires a model_id."
                )
            model_id = model_id.strip()
            params_by_model = select_model_params(params, model_id)
        else:
            if not isinstance(endpoint_name, str) or not endpoint_name.strip():
                raise AWSConfigurationError(
                    f"Agent {name!r} (sagemaker) requires an endpoint_name."
                )
            endpoint_name = endpoint_name.strip()
        configs[name] = AgentModelConfig(
            provider=provider,
            model_id=model_id if provider == "bedrock" else None,
            endpoint_name=endpoint_name if provider == "sagemaker" else None,
            params=dict(params_by_model),
        )
    return configs
