import os
from pathlib import Path
from typing import Any

import pytest

import provider.aws_service.bedrock as bedrock_module
from provider.aws_service.bedrock import create_bedrock_client
from provider.aws_service.settings import AWSSettings, load_aws_settings


class FakeCredentials:
    method = "env"


class FakeSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get_credentials(self) -> FakeCredentials:
        return FakeCredentials()

    def client(self, service: str, **kwargs: Any) -> object:
        self.calls.append((service, kwargs))
        return {"service": service}


def configured_settings(tmp_path: Path, *, ca_bundle: bool = False):
    ca_line = ""
    if ca_bundle:
        (tmp_path / "ca.pem").write_text("certificate", encoding="utf-8")
        ca_line = 'aws_ca_bundle = "ca.pem"\n'
    config_path = tmp_path / "aws.toml"
    config_path.write_text(
        """
[aws]
aws_default_region = "us-east-1"
bedrock_runtime_region = "us-east-1"
bedrock_runtime_endpoint_url = "https://bedrock-runtime.us-east-1.amazonaws.com"
""".lstrip()
        + ca_line,
        encoding="utf-8",
    )
    return load_aws_settings(config_path)


def test_constructs_one_runtime_client(tmp_path: Path) -> None:
    session = FakeSession()

    runtime = create_bedrock_client(
        configured_settings(tmp_path, ca_bundle=True),
        session=session,
    )

    assert runtime == {"service": "bedrock-runtime"}
    assert len(session.calls) == 1
    service, arguments = session.calls[0]
    assert service == "bedrock-runtime"
    assert arguments["region_name"] == "us-east-1"
    assert arguments["endpoint_url"] == (
        "https://bedrock-runtime.us-east-1.amazonaws.com"
    )
    assert arguments["verify"] == str(tmp_path / "ca.pem")
    assert arguments["config"].connect_timeout == 10
    assert arguments["config"].read_timeout == 120
    assert arguments["config"].retries == {
        "max_attempts": 3,
        "mode": "standard",
    }


def test_client_loads_credentials_from_dotenv(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env_path = tmp_path / ".env"
    env_path.write_text(
        "AWS_ACCESS_KEY_ID=test-access-key\n"
        "AWS_SECRET_ACCESS_KEY=test-secret-key\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    monkeypatch.delenv("AWS_SECRET_ACCESS_KEY", raising=False)
    session = FakeSession()
    monkeypatch.setattr(bedrock_module, "DEFAULT_ENV_FILE", env_path)
    monkeypatch.setattr(bedrock_module.boto3, "Session", lambda: session)

    create_bedrock_client(AWSSettings())

    assert os.environ["AWS_ACCESS_KEY_ID"] == "test-access-key"
    assert os.environ["AWS_SECRET_ACCESS_KEY"] == "test-secret-key"
    assert len(session.calls) == 1
