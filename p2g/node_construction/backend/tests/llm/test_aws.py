import hashlib
import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from botocore.credentials import SSOCredentialFetcher, SSOProvider, SSOTokenProvider
from botocore.exceptions import ClientError, EndpointConnectionError, NoCredentialsError, ProfileNotFound, UnauthorizedSSOTokenError

from botocore.utils import JSONFileCache

from llm import bedrock
from llm.aws_errors import AWSInvocationError, GuardedModel, aws_invocation_errors
from llm.jobs import FeatureJobs
from llm.aws_settings import DEFAULT_CONFIG, AWSConfigurationError, load_settings
from test_jobs import ANSWER, FakeModel, dataset


def client_error(code: str, status: int) -> ClientError:
    response = {
        "Error": {"Code": code, "Message": "secret response body"},
        "ResponseMetadata": {"HTTPStatusCode": status, "RequestId": "req-1"},
    }
    return ClientError(response, "Converse")


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "aws.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_shipped_config_loads() -> None:
    settings = load_settings(DEFAULT_CONFIG)

    assert settings.model.model_id == "global.anthropic.claude-haiku-5-5"
    assert settings.effective_region == "us-east-1"
    assert settings.model.temperature is None


def test_settings_client_arguments_and_overrides(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        '[aws]\naws_default_region = "eu-west-1"\nbedrock_runtime_endpoint_url = "https://vpce.example.com"\n'
        'aws_ca_bundle = "certs/ca.pem"\nread_timeout = 42\nmax_attempts = 5\n'
        '[model]\nmodel_id = "m1"\ntemperature = 0\n',
    )
    settings = load_settings(path)
    arguments = settings.bedrock_client_arguments

    assert arguments["region_name"] == "eu-west-1"
    assert arguments["endpoint_url"] == "https://vpce.example.com"
    assert arguments["verify"] == str((tmp_path / "certs" / "ca.pem").resolve())
    assert arguments["config"].read_timeout == 42
    assert arguments["config"].retries["max_attempts"] == 5
    assert settings.model.temperature == 0.0
    assert settings.diagnostics()["endpoint_host"] == "vpce.example.com"

    overridden = settings.with_overrides(model_id="m2", region="us-west-2")
    assert (overridden.model.model_id, overridden.effective_region) == ("m2", "us-west-2")
    assert settings.model.model_id == "m1"


def test_settings_errors(tmp_path: Path) -> None:
    with pytest.raises(AWSConfigurationError):
        load_settings(tmp_path / "missing.toml")
    with pytest.raises(AWSConfigurationError):
        load_settings(write(tmp_path, "not = [valid"))
    with pytest.raises(AWSConfigurationError, match="model_id"):
        load_settings(write(tmp_path, "[aws]\naws_default_region = 'us-east-1'\n"))


@pytest.mark.parametrize(
    ("error", "retryable"),
    [
        (client_error("ThrottlingException", 429), True),
        (client_error("InternalServerException", 500), True),
        (client_error("AccessDeniedException", 403), False),
        (client_error("ValidationException", 400), False),
        (EndpointConnectionError(endpoint_url="https://x"), True),
        (NoCredentialsError(), False),
    ],
)
def test_sdk_errors_are_normalised(error: Exception, retryable: bool) -> None:
    with pytest.raises(AWSInvocationError) as caught, aws_invocation_errors("m1"):
        raise error

    assert caught.value.retryable is retryable
    assert caught.value.model_id == "m1"
    assert "secret response body" not in str(caught.value)
    assert "AWS call failed" in str(caught.value)


def test_client_error_details_in_message() -> None:
    with pytest.raises(AWSInvocationError) as caught, aws_invocation_errors("m1"):
        raise client_error("ThrottlingException", 429)

    assert "ThrottlingException" in str(caught.value)
    assert "status_code=429" in str(caught.value)
    assert "request_id=req-1" in str(caught.value)


def test_other_errors_pass_through() -> None:
    with pytest.raises(ValueError, match="bug"), aws_invocation_errors("m1"):
        raise ValueError("bug")


class FailingModel:
    def invoke(self, _messages: object) -> object:
        raise client_error("ThrottlingException", 429)


def test_guarded_model_wraps_and_job_reports_it() -> None:
    assert GuardedModel(FakeModel(json.dumps(ANSWER)), "m1").invoke([]).content

    jobs = FeatureJobs()
    job = jobs.start(dataset(), GuardedModel(FailingModel(), "m1"))
    for _ in range(100):
        snapshot = jobs.get(str(job["job_id"]))
        assert snapshot is not None
        if snapshot["status"] != "running":
            break
        time.sleep(0.05)

    assert snapshot["status"] == "error"
    assert snapshot["error"].startswith("AWS call failed") and "retryable" in snapshot["error"]


START_URL = "https://example.awsapps.com/start"
SSO_CONFIG = (
    "[profile dev]\nsso_start_url = %s\nsso_region = us-east-1\nsso_account_id = 123456789012\n"
    "sso_role_name = Dev\nregion = us-east-1\n" % START_URL
)


@pytest.fixture
def clean_aws(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A throw-away HOME and AWS config, with no AWS variables from the real shell."""

    for name in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE", "AWS_DEFAULT_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "config"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "credentials"))
    monkeypatch.setattr(bedrock, "ENV_FILE", tmp_path / ".env")
    # botocore resolves its cache folders at import time, so point them into tmp_path as well
    for provider in (SSOProvider, SSOTokenProvider):
        monkeypatch.setattr(provider, "_SSO_TOKEN_CACHE_DIR", str(tmp_path / ".aws" / "sso" / "cache"))
    original_init = JSONFileCache.__init__
    monkeypatch.setattr(JSONFileCache, "__init__", lambda self, working_dir=None, *a, **k: original_init(self, working_dir or str(tmp_path / "boto-cache"), *a, **k))
    return tmp_path


def write_sso_login(home: Path, expires_in: timedelta) -> None:
    cache = home / ".aws" / "sso" / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    expires = (datetime.now(timezone.utc) + expires_in).strftime("%Y-%m-%dT%H:%M:%SZ")
    name = hashlib.sha1(START_URL.encode()).hexdigest() + ".json"
    (cache / name).write_text(json.dumps({"accessToken": "tok", "expiresAt": expires, "startUrl": START_URL}))


def stub_sso_portal(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(self: SSOCredentialFetcher) -> dict[str, object]:
        token = self._token_loader(self._start_url)
        if datetime.fromisoformat(token["expiresAt"].replace("Z", "+00:00")) < datetime.now(timezone.utc):
            raise UnauthorizedSSOTokenError  # what the SSO portal answers for an expired token
        expiry = datetime.now(timezone.utc) + timedelta(hours=1)
        return {"ProviderType": "sso", "Credentials": {"AccessKeyId": "ASIAFAKE", "SecretAccessKey": "s", "SessionToken": "t", "Expiration": expiry}}

    monkeypatch.setattr(SSOCredentialFetcher, "_get_credentials", fake)


def test_sso_login_works_without_env_file(clean_aws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (clean_aws / "config").write_text(SSO_CONFIG)
    write_sso_login(clean_aws, timedelta(hours=1))
    stub_sso_portal(monkeypatch)
    monkeypatch.setenv("AWS_PROFILE", "dev")
    settings = load_settings()

    assert not (clean_aws / ".env").exists()
    assert bedrock.probe_credentials(settings) == "credentials: sso"
    assert bedrock.build_model(settings).model_id == settings.model.model_id


def test_expired_sso_login_gives_login_hint(clean_aws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (clean_aws / "config").write_text(SSO_CONFIG)
    write_sso_login(clean_aws, -timedelta(hours=1))
    stub_sso_portal(monkeypatch)
    monkeypatch.setenv("AWS_PROFILE", "dev")

    line = bedrock.probe_credentials(load_settings())

    assert line.startswith("WARNING") and "aws sso login --profile dev" in line
    assert bedrock.build_model(load_settings())  # building the model must not need a valid login


def test_env_file_keys_are_used_and_do_not_override_the_shell(clean_aws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (clean_aws / ".env").write_text("AWS_ACCESS_KEY_ID=AKIAFROMENVFILE\nAWS_SECRET_ACCESS_KEY=secret\nAWS_REGION=us-east-1\n")
    settings = load_settings()

    assert bedrock.probe_credentials(settings) == "credentials: env"
    import os

    assert os.environ["AWS_ACCESS_KEY_ID"] == "AKIAFROMENVFILE"
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAFROMSHELL")
    bedrock.load_credential_source(settings)
    assert os.environ["AWS_ACCESS_KEY_ID"] == "AKIAFROMSHELL"


def test_no_credentials_and_empty_env_values_do_not_crash(clean_aws: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = load_settings()
    line = bedrock.probe_credentials(settings)
    assert line.startswith("WARNING") and "aws sso login" in line and ".env" in line

    (clean_aws / ".env").write_text("AWS_ACCESS_KEY_ID=\nAWS_SECRET_ACCESS_KEY=\n")
    monkeypatch.delenv("AWS_ACCESS_KEY_ID", raising=False)
    assert bedrock.probe_credentials(settings).startswith("WARNING")
    assert bedrock.build_model(settings)


@pytest.mark.usefixtures("clean_aws")
def test_unknown_profile_is_reported_when_building(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AWS_PROFILE", "nope")

    with pytest.raises(AWSInvocationError, match="does not exist"):
        bedrock.build_model(load_settings())


def test_hints_for_credential_errors() -> None:
    with pytest.raises(AWSInvocationError, match="aws sso login"), aws_invocation_errors("m"):
        raise NoCredentialsError
    with pytest.raises(AWSInvocationError, match="does not exist"), aws_invocation_errors("m"):
        raise ProfileNotFound(profile="x")
    with pytest.raises(AWSInvocationError, match="take priority over SSO"), aws_invocation_errors("m"):
        raise client_error("ExpiredTokenException", 403)
