"""Offline public provider/session contracts using real adapters and fake transports."""

import asyncio
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from botocore.exceptions import ClientError, NoCredentialsError

from provider import (
    ModelProvider,
    ModelSelection,
    ProviderConfigurationError,
    ProviderInvocationError,
    ProviderUnavailableError,
)

BEDROCK_ID = "global.amazon.nova-2-lite-v1:0"
CONFIG = f"""
[agents.executor]
model = "{BEDROCK_ID}"
[agents.executor.models."{BEDROCK_ID}"]
provider = "bedrock"
max_tokens = 4096
[agents.executor.models.endpoint]
provider = "sagemaker"
max_tokens = 1024

[agents.other]
model = "{BEDROCK_ID}"
[agents.other.models."{BEDROCK_ID}"]
provider = "bedrock"
max_tokens = 2048

[agents.openrouter]
model = "test/model"
[agents.openrouter.models."test/model"]
provider = "openrouter"
reasoning_effort = "high"

[agents.codex]
model = "codex-model"
[agents.codex.models."codex-model"]
provider = "codex"
reasoning_effort = "medium"
"""


def sdk_failure(status: int = 503) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": "ServiceUnavailable", "Message": "private-prompt secret-key"},
            "ResponseMetadata": {"HTTPStatusCode": status, "RequestId": "request-fixture"},
        },
        "Invoke",
    )


class EventBody:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.closes = 0

    def __iter__(self):
        yield {"PayloadPart": {"Bytes": b'data: {"choices":[{"delta":{"content":"done"}}]}\n\n'}}
        if self.fail:
            raise sdk_failure()
        yield {"PayloadPart": {"Bytes": b"data: [DONE]\n\n"}}

    def close(self) -> None:
        self.closes += 1


class AWSClient:
    def __init__(self, service: str, arguments: dict) -> None:
        self.service = service
        self.arguments = arguments
        self.meta = SimpleNamespace(region_name=arguments["region_name"])
        self.closes = 0
        self.barrier: Barrier | None = None
        self.error: Exception | None = None
        self.stream_failure = False
        self.bodies: list[EventBody] = []

    def close(self) -> None:
        self.closes += 1

    def _enter_request(self) -> None:
        if self.barrier is not None:
            self.barrier.wait(timeout=5)
        if self.error is not None:
            raise self.error

    def converse(self, **kwargs):
        self._enter_request()
        return {
            "output": {"message": {"role": "assistant", "content": [{"text": "done"}]}},
            "stopReason": "end_turn",
            "usage": {"inputTokens": 2, "outputTokens": 1, "totalTokens": 3},
            "metrics": {"latencyMs": 1},
        }

    def converse_stream(self, **kwargs):
        self._enter_request()

        def events():
            yield {"messageStart": {"role": "assistant"}}
            yield {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "done"}}}
            if self.stream_failure:
                raise sdk_failure()
            yield {"messageStop": {"stopReason": "end_turn"}}

        return {"stream": events()}

    def invoke_endpoint_with_response_stream(self, **kwargs):
        self._enter_request()
        body = EventBody(fail=self.stream_failure)
        self.bodies.append(body)
        return {"Body": body}


@pytest.fixture
def configured_provider(tmp_path, monkeypatch):
    import provider.config as config
    import provider.aws_service.bedrock as bedrock
    import provider.aws_service.sagemaker as sagemaker

    path = tmp_path / "agents.toml"
    path.write_text(CONFIG, encoding="utf-8")
    aws_path = tmp_path / "aws.toml"
    aws_path.write_text(
        '[aws]\nbedrock_runtime_region="us-east-1"\n'
        'sagemaker_runtime_region="us-west-2"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "DEFAULT_ENV_FILE", tmp_path / ".env")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPEN_ROUTER_APIKEY", raising=False)
    clients: list[AWSClient] = []
    sessions = []

    class AWSSession:
        def __init__(self):
            sessions.append(self)

        def get_credentials(self):
            return object()

        def client(self, service, **arguments):
            client = AWSClient(service, arguments)
            clients.append(client)
            return client

    monkeypatch.setattr(bedrock.boto3, "Session", AWSSession)
    monkeypatch.setattr(bedrock, "load_dotenv", lambda *a, **k: pytest.fail("Adapter loaded .env"))
    monkeypatch.setattr(sagemaker, "load_dotenv", lambda *a, **k: pytest.fail("Adapter loaded .env"))
    monkeypatch.setattr(bedrock, "load_aws_settings", lambda: pytest.fail("Adapter loaded settings"))
    monkeypatch.setattr(sagemaker, "load_aws_settings", lambda: pytest.fail("Adapter loaded settings"))
    return ModelProvider(path, aws_config_path=aws_path), clients, sessions


def test_validation_and_empty_sessions_create_no_transports(configured_provider):
    provider, clients, aws_sessions = configured_provider
    provider.validate([
        ModelSelection("executor"), ModelSelection("executor", "endpoint"),
        ModelSelection("openrouter"), ModelSelection("codex"),
    ])
    with provider.open() as session:
        assert session.usage is None
        assert clients == aws_sessions == []
    assert clients == aws_sessions == []
    with pytest.raises(ProviderConfigurationError):
        provider.validate([ModelSelection("executor", "missing")])


def test_session_usage_sums_handles_across_scopes_profiles_models_and_not_sessions(configured_provider):
    provider, _, _ = configured_provider
    with provider.open() as first, provider.open() as second:
        review = first.resolve(ModelSelection("executor"), scope="flow/node/review/attempt/1")
        alias = first.resolve(
            ModelSelection("executor", BEDROCK_ID), scope="flow/node/review/attempt/1",
        )
        extract = first.resolve(
            ModelSelection("executor", "endpoint"), scope="flow/node/review/attempt/1",
        )
        other_profile = first.resolve(ModelSelection("other"), scope="flow/node/review/attempt/1")
        uncalled = first.resolve(ModelSelection("executor"), scope="flow/node/review/attempt/2")
        other_session = second.resolve(ModelSelection("executor"), scope="flow/node/review/attempt/1")
        assert alias is review
        assert review.usage is uncalled.usage is None

        review.model.bind_tools([{
            "name": "noop", "description": "Do nothing.",
            "parameters": {"type": "object", "properties": {}},
        }]).invoke("Review.")
        asyncio.run(alias.model.ainvoke("Review again."))
        extract.model.invoke("Extract.")
        other_profile.model.invoke("Other settings.")
        other_session.model.invoke("Independent execution.")

        assert review.usage["input_tokens"] == 4
        assert review.usage["output_tokens"] == 2
        assert other_profile.usage["input_tokens"] == 2
        assert other_session.usage["input_tokens"] == 2
        assert first.usage["input_tokens"] == 6
        assert first.usage["output_tokens"] == 3
        assert second.usage["input_tokens"] == 2

        first.usage["input_tokens"] = 200
        review.usage["input_tokens"] = 100
        assert review.usage["input_tokens"] == 4
        assert first.usage["input_tokens"] == 6

    with pytest.raises(ProviderUnavailableError, match="closed"):
        first.usage


def test_model_params_defaults_are_validated_isolated_and_used_by_sessions(configured_provider, tmp_path):
    original, clients, aws_sessions = configured_provider
    configured = ModelProvider(
        tmp_path / "agents.toml", aws_config_path=tmp_path / "aws.toml",
        model_params_defaults={"executor": "endpoint"},
    )
    assert configured.describe(ModelSelection("executor")).model_id == "endpoint"
    assert original.describe(ModelSelection("executor")).model_id == BEDROCK_ID
    assert (tmp_path / "agents.toml").read_text(encoding="utf-8") == CONFIG
    assert clients == aws_sessions == []
    with configured.open() as session:
        selected = session.resolve(ModelSelection("executor"), scope="attempt")
        assert selected.metadata.model_id == "endpoint"
        assert session.resolve(ModelSelection("executor", "endpoint"), scope="attempt") is selected
        explicit = session.resolve(ModelSelection("executor", BEDROCK_ID), scope="attempt")
        assert explicit.metadata.model_id == BEDROCK_ID
        assert session.resolve(ModelSelection("other"), scope="other").metadata.model_id == BEDROCK_ID
    assert all(client.closes == 1 for client in clients)
    with configured.open() as session:
        assert session.resolve(ModelSelection("executor"), scope="next").metadata.model_id == "endpoint"
    assert original.describe(ModelSelection("executor")).model_id == BEDROCK_ID
    assert all(client.closes == 1 for client in clients)


@pytest.mark.parametrize("model_params_defaults", [
    {"executor": "missing"}, {"missing": BEDROCK_ID},
    {"executor": ""}, {"executor": None},
])
def test_invalid_model_params_defaults_fail_before_client_creation(
    configured_provider, tmp_path, model_params_defaults,
):
    _, clients, aws_sessions = configured_provider
    with pytest.raises(ProviderConfigurationError):
        ModelProvider(tmp_path / "agents.toml", model_params_defaults=model_params_defaults)
    assert clients == aws_sessions == []


def test_on_demand_mixed_provider_example_and_canonical_cache(configured_provider):
    provider, clients, _ = configured_provider
    default = ModelSelection("executor")
    override = ModelSelection("executor", "endpoint")
    provider.validate([default, override])
    with provider.open() as session:
        review = session.resolve(default, scope="flow-1/review/attempt-1")
        extract = session.resolve(override, scope="flow-1/extract/attempt-1")
        assert review.model.invoke("Review.").content == "done"
        assert extract.model.invoke("Extract.").content == "done"
        assert session.resolve(default, scope="flow-1/review/attempt-1") is review
        assert session.resolve(
            ModelSelection("executor", BEDROCK_ID), scope="flow-1/review/attempt-1",
        ) is review
        assert session.resolve(override, scope="flow-1/extract/attempt-1") is extract
        assert all(client.closes == 0 for client in clients)
        assert review.metadata.model_dump(mode="json") == {
            "profile": "executor", "model_id": BEDROCK_ID, "provider": "bedrock",
            "parameters": {"max_tokens": 4096}, "region": "us-east-1",
        }
        assert extract.metadata.region == "us-west-2"
        assert extract.metadata.parameters == {"max_tokens": 1024}
    assert len(clients) == 2
    assert all(client.closes == 1 for client in clients)


def test_alternating_selections_scopes_profiles_and_sessions_are_isolated(configured_provider):
    provider, clients, _ = configured_provider
    with provider.open() as first, provider.open() as second:
        default = first.resolve(ModelSelection("executor"), scope="one")
        override = first.resolve(ModelSelection("executor", "endpoint"), scope="one")
        assert first.resolve(ModelSelection("executor"), scope="one") is default
        assert first.resolve(ModelSelection("executor", "endpoint"), scope="one") is override
        other_scope = first.resolve(ModelSelection("executor"), scope="two")
        other_profile = first.resolve(ModelSelection("other"), scope="one")
        other_session = second.resolve(ModelSelection("executor"), scope="one")
        assert len({id(h.model) for h in (default, override, other_scope, other_profile, other_session)}) == 5
        assert default.model.client is other_scope.model.client is other_profile.model.client
        assert other_profile.model.max_tokens == 2048
        assert other_session.model.client is not default.model.client
        assert len(clients) == 3
    assert all(client.closes == 1 for client in clients)


def test_independent_providers_really_invoke_concurrently(configured_provider):
    provider, clients, _ = configured_provider
    with provider.open() as session:
        handles = [
            session.resolve(ModelSelection("executor"), scope="review"),
            session.resolve(ModelSelection("executor", "endpoint"), scope="extract"),
        ]
        barrier = Barrier(2)
        for client in clients:
            client.barrier = barrier
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(handle.model.invoke, "Work.") for handle in handles]
            assert [future.result(timeout=10).content for future in futures] == ["done", "done"]
        review, extract = handles
        assert review.metadata.provider == "bedrock"
        assert review.usage["input_tokens"] == 2
        assert extract.metadata.provider == "sagemaker"
        assert extract.usage is not None
        assert session.usage["input_tokens"] == 2
    assert all(client.closes == 1 for client in clients)


def test_concurrent_first_resolution_constructs_shared_clients_once(configured_provider):
    provider, clients, aws_sessions = configured_provider
    with provider.open() as session:
        barrier = Barrier(8)

        def resolve(index):
            barrier.wait(timeout=5)
            selection = ModelSelection("executor", "endpoint" if index % 2 else None)
            return session.resolve(selection, scope=f"agent-{index}")

        with ThreadPoolExecutor(max_workers=8) as pool:
            handles = list(pool.map(resolve, range(8)))
        assert len({id(handle.model) for handle in handles}) == 8
        assert len(clients) == 2
        assert len(aws_sessions) == 1
        assert {(client.service, client.meta.region_name) for client in clients} == {
            ("bedrock-runtime", "us-east-1"), ("sagemaker-runtime", "us-west-2"),
        }
        with ThreadPoolExecutor(max_workers=8) as pool:
            same = list(pool.map(
                lambda _: session.resolve(ModelSelection("executor"), scope="same"), range(8),
            ))
        assert all(handle is same[0] for handle in same)
    assert all(client.closes == 1 for client in clients)


@pytest.mark.parametrize("scope", ["", " ", None, 7])
def test_bad_scope_and_closed_session_fail_publicly(configured_provider, scope):
    provider, clients, _ = configured_provider
    with provider.open() as session:
        with pytest.raises(ProviderConfigurationError, match="scope"):
            session.resolve(ModelSelection("executor"), scope=scope)
    session.close()
    with pytest.raises(ProviderUnavailableError, match="closed"):
        session.resolve(ModelSelection("executor"), scope="valid")
    assert not clients


def test_partial_model_initialization_and_interruption_close_clients(configured_provider):
    from pydantic import BaseModel, ValidationError
    import provider.aws_service.sagemaker as sagemaker

    class Parameters(BaseModel):
        count: int

    with pytest.raises(ValidationError) as invalid:
        Parameters(count="private-value")
    provider, clients, _ = configured_provider
    with pytest.raises(KeyboardInterrupt):
        with provider.open() as session:
            review = session.resolve(ModelSelection("executor"), scope="review")
            with patch.object(sagemaker, "create_sagemaker_chat_model", side_effect=invalid.value):
                with pytest.raises(ProviderConfigurationError) as caught:
                    session.resolve(ModelSelection("executor", "endpoint"), scope="extract")
            assert caught.value.__cause__ is invalid.value
            assert "private-value" not in str(caught.value)
            assert review.model.invoke("Still usable.").content == "done"
            raise KeyboardInterrupt
    assert len(clients) == 2
    assert all(client.closes == 1 for client in clients)


def test_initialization_sdk_failure_is_safe_and_attributed(configured_provider):
    import provider.aws_service.sagemaker as sagemaker

    provider, clients, _ = configured_provider
    error = NoCredentialsError()
    with provider.open() as session:
        session.resolve(ModelSelection("executor"), scope="one")
        with patch.object(sagemaker, "create_sagemaker_client", side_effect=error):
            with pytest.raises(ProviderUnavailableError) as caught:
                session.resolve(ModelSelection("executor", "endpoint"), scope="two")
        assert caught.value.__cause__ is error
        assert caught.value.provider == "sagemaker"
        assert caught.value.model_id == "endpoint"
    assert len(clients) == 1 and clients[0].closes == 1


def test_missing_selected_aws_settings_fail_publicly(configured_provider, tmp_path):
    provider, clients, _ = configured_provider
    (tmp_path / "aws.toml").unlink()
    with provider.open() as session:
        with pytest.raises(ProviderConfigurationError) as caught:
            session.resolve(ModelSelection("executor"), scope="one")
        assert caught.value.model_id == BEDROCK_ID
        assert caught.value.provider == "bedrock"
    assert not clients


def test_aws_config_path_none_only_fails_for_aws_models(configured_provider, tmp_path):
    _, clients, _ = configured_provider
    provider = ModelProvider(tmp_path / "agents.toml", aws_config_path=None)
    assert provider.describe(ModelSelection("openrouter")).provider == "openrouter"
    with pytest.raises(ProviderConfigurationError):
        provider.describe(ModelSelection("executor"))
    with provider.open() as session:
        with pytest.raises(ProviderConfigurationError) as caught:
            session.resolve(ModelSelection("executor"), scope="one")
        assert caught.value.provider == "bedrock"
    assert not clients


@pytest.mark.parametrize("provider_kind,identity", [("bedrock", None), ("sagemaker", "endpoint")])
@pytest.mark.parametrize("operation", ["invoke", "ainvoke", "stream", "astream"])
def test_sdk_request_and_stream_errors_are_public_safe_and_cleaned(
    configured_provider, provider_kind, identity, operation,
):
    provider, clients, _ = configured_provider
    with provider.open() as session:
        handle = session.resolve(ModelSelection("executor", identity), scope="agent")
        client = clients[0]
        if operation in {"stream", "astream"}:
            client.stream_failure = True
        else:
            client.error = sdk_failure()
        with pytest.raises(ProviderInvocationError) as caught:
            if operation == "invoke":
                handle.model.invoke("private-prompt")
            elif operation == "stream":
                list(handle.model.stream("private-prompt"))
            else:
                async def request():
                    if operation == "ainvoke":
                        await handle.model.ainvoke("private-prompt")
                    else:
                        return [chunk async for chunk in handle.model.astream("private-prompt")]
                asyncio.run(request())
        error = caught.value
        assert isinstance(error.__cause__, ClientError)
        assert error.provider == provider_kind
        assert error.model_id == (identity or BEDROCK_ID)
        assert error.retryable is True
        assert error.diagnostics["status_code"] == 503
        assert error.diagnostics["request_id"] == "request-fixture"
        assert "private-prompt" not in str(error)
        assert "secret-key" not in str(error)
        assert client.closes == 0
        assert all(body.closes == 1 for body in client.bodies)
        assert handle.usage is not None
        assert handle.metadata.provider == provider_kind
    assert client.closes == 1


@pytest.mark.parametrize("identity", [None, "endpoint"])
def test_caller_errors_are_not_misclassified(configured_provider, identity):
    provider, clients, _ = configured_provider
    with provider.open() as session:
        model = session.resolve(ModelSelection("executor", identity), scope="agent").model
        error = ValueError("Caller failure")
        clients[0].error = error
        with pytest.raises(ValueError) as caught:
            model.invoke("Work.")
        assert caught.value is error
    assert clients[0].closes == 1


@pytest.mark.parametrize("identity", [None, "endpoint"])
def test_permanent_aws_request_failure_is_not_retryable(configured_provider, identity):
    provider, clients, _ = configured_provider
    with provider.open() as session:
        model = session.resolve(ModelSelection("executor", identity), scope="agent").model
        error = ClientError({
            "Error": {"Code": "AccessDeniedException", "Message": "fixture-secret"},
            "ResponseMetadata": {"HTTPStatusCode": 403},
        }, "Invoke")
        clients[0].error = error
        with pytest.raises(ProviderInvocationError) as caught:
            model.invoke("Work.")
        assert caught.value.__cause__ is error
        assert caught.value.retryable is False
        assert "fixture-secret" not in str(caught.value)
    assert clients[0].closes == 1


@pytest.mark.parametrize(
    "selected,missing,normalized",
    [
        ("openrouter", "langchain_openrouter", True),
        ("openrouter", "openrouter", True),
        ("codex", "openai_codex", True),
        ("openrouter", "unrelated_bug", False),
        ("codex", "unrelated_bug", False),
        ("codex", "openai_codex.unrelated_bug", False),
        ("openrouter", "langchain_openrouter.unrelated_bug", False),
    ],
)
def test_optional_imports_are_lazy_and_only_expected_missing_extras_are_translated(
    tmp_path, selected, missing, normalized,
):
    path = tmp_path / "agents.toml"
    path.write_text(CONFIG, encoding="utf-8")
    script = """
import importlib.abc
import sys
sys.path.insert(0, "src")
class MissingOptional(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == f"provider.{sys.argv[2]}_provider.model":
            raise ModuleNotFoundError("private import text", name=sys.argv[3])
sys.meta_path.insert(0, MissingOptional())
from provider import ModelProvider, ModelSelection, ProviderUnavailableError
import provider.config as config
config.DEFAULT_ENV_FILE = config.Path(sys.argv[1]).parent / ".env"
provider = ModelProvider(sys.argv[1], aws_config_path="missing-aws.toml")
provider.validate([ModelSelection(sys.argv[2])])
with provider.open() as session:
    assert not any(name.startswith(("provider.aws_service", "boto3", "openai_codex",
        "langchain_openrouter", "executor", "deepagents")) for name in sys.modules)
    try:
        session.resolve(ModelSelection(sys.argv[2]), scope="one")
    except ProviderUnavailableError as error:
        assert sys.argv[4] == "True"
        assert error.provider == sys.argv[2]
        assert error.model_id
        assert error.__cause__.name == sys.argv[3]
        assert "private import text" not in str(error)
    except ModuleNotFoundError as error:
        assert sys.argv[4] == "False"
        assert error.name == sys.argv[3]
    else:
        raise AssertionError("Missing import succeeded")
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(path), selected, missing, str(normalized)],
        cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=45,
    )
    assert result.returncode == 0, result.stderr


def test_openrouter_credentials_metadata_invocation_and_cleanup(configured_provider, monkeypatch):
    pytest.importorskip("langchain_openrouter")
    from langchain_core.outputs import ChatGeneration, ChatResult
    from langchain_core.messages import AIMessage
    from langchain_openrouter import ChatOpenRouter
    import provider.openrouter_provider.model as openrouter

    provider, clients, _ = configured_provider
    resources = []

    build_client = ChatOpenRouter._build_client

    def build(self):
        client = build_client(self)
        resources.append((client.sdk_configuration.client, client.sdk_configuration.async_client))
        return client

    monkeypatch.setattr(ChatOpenRouter, "_build_client", build)
    monkeypatch.setattr(openrouter, "load_dotenv", lambda *a, **k: pytest.fail("Adapter loaded .env"))
    with provider.open() as session:
        with pytest.raises(ProviderUnavailableError) as caught:
            session.resolve(ModelSelection("openrouter"), scope="one")
        assert caught.value.model_id == "test/model"
        monkeypatch.setenv("OPEN_ROUTER_APIKEY", "fixture-secret")
        first = session.resolve(ModelSelection("openrouter"), scope="one")
        second = session.resolve(ModelSelection("openrouter"), scope="two")
        assert first.model is not second.model
        assert first.model.client is second.model.client
        assert first.model.openrouter_api_key.get_secret_value() == "fixture-secret"
        assert first.model.reasoning == {"effort": "high"}
        assert first.metadata.provider == "openrouter"
        assert first.metadata.region is None
        assert "fixture-secret" not in json.dumps(first.metadata.model_dump(mode="json"))
        result = ChatResult(generations=[ChatGeneration(message=AIMessage(content="done"))])
        with patch.object(openrouter.BenchmarkChatOpenRouter, "_send_request", return_value={}), patch.object(
            openrouter.BenchmarkChatOpenRouter, "_create_chat_result", return_value=result,
        ):
            assert first.model.invoke("Work.").content == "done"
        assert session.resolve(ModelSelection("openrouter"), scope="one") is first
        with provider.open() as independent:
            other = independent.resolve(ModelSelection("openrouter"), scope="one")
            assert other.model.client is not first.model.client
        assert all(transport.is_closed for transport in resources[1])
        assert all(not transport.is_closed for transport in resources[0])
        monkeypatch.setenv("OPENROUTER_API_BASE", "https://alternate.invalid")
        alternate = session.resolve(ModelSelection("openrouter"), scope="alternate")
        assert alternate.model.client is not first.model.client
        monkeypatch.setenv("OPEN_ROUTER_APIKEY", "another-fixture-secret")
        rotated = session.resolve(ModelSelection("openrouter"), scope="rotation")
        assert rotated.model.client is not alternate.model.client
    assert not clients
    assert len(resources) == 4
    assert all(transport.is_closed for pair in resources for transport in pair)


@pytest.mark.parametrize("startup_failure", [True, False])
def test_codex_is_lazy_scoped_and_cleans_up_partial_startup(
    configured_provider, monkeypatch, startup_failure,
):
    pytest.importorskip("openai_codex")
    from openai_codex import TransportClosedError
    import provider.codex_provider.model as codex

    provider, clients, _ = configured_provider
    resources = []
    failure = TransportClosedError("private-prompt secret-key")

    class Client:
        def __init__(self, config):
            self.closes = 0
            resources.append(self)

        def account(self):
            if startup_failure:
                raise failure
            return SimpleNamespace(requires_openai_auth=False, account=object())

        def models(self):
            return SimpleNamespace(data=[SimpleNamespace(
                id="codex-model", model="codex-model", is_default=True,
                default_reasoning_effort="medium",
            )])

        def thread_start(self, **kwargs):
            return SimpleNamespace(run=lambda *a, **k: SimpleNamespace(
                final_response='{"content":"done","tool_calls":[]}',
                usage=None, id="turn-fixture", duration_ms=1,
            ))

        def close(self):
            self.closes += 1

    monkeypatch.setattr(codex, "Codex", Client)
    with provider.open() as session:
        first = session.resolve(ModelSelection("codex"), scope="one")
        second = session.resolve(ModelSelection("codex"), scope="two")
        assert first.model is not second.model
        assert first.model.reasoning_effort == "medium"
        assert first.metadata.provider == "codex"
        assert first.metadata.region is None
        assert resources == clients == []
        if startup_failure:
            with pytest.raises(ProviderUnavailableError) as caught:
                first.model.invoke("Work.")
            assert caught.value.__cause__ is failure
            assert caught.value.provider == "codex"
            assert caught.value.model_id == "codex-model"
            assert "private-prompt" not in str(caught.value)
            assert resources[0].closes == 1
        else:
            assert first.model.invoke("Work.").content == "done"
            assert first.model.invoke("Again.").content == "done"
            assert second.model.invoke("Other node.").content == "done"
            assert len(resources) == 1
            assert resources[0].closes == 0
            directory = Path(first.model._directory.name)
            assert directory.is_dir()
    assert resources[0].closes == 1
    if not startup_failure:
        assert not directory.exists()


def test_openrouter_partial_context_initialization_is_normalized_and_closed(
    configured_provider, monkeypatch,
):
    pytest.importorskip("langchain_openrouter")
    import httpx
    from langchain_openrouter import ChatOpenRouter

    provider, clients, _ = configured_provider
    resources = []
    failure = httpx.ConnectError("private-prompt fixture-secret")

    class Client:
        exits = 0
        async_exits = 0
        sdk_configuration = SimpleNamespace(client_supplied=False, async_client_supplied=False)

        def __enter__(self):
            raise failure

        def __exit__(self, *args):
            self.exits += 1

        async def __aexit__(self, *args):
            self.async_exits += 1

    def build(self):
        resource = Client()
        resources.append(resource)
        return resource

    monkeypatch.setattr(ChatOpenRouter, "_build_client", build)
    monkeypatch.setenv("OPENROUTER_API_KEY", "fixture-secret")
    with provider.open() as session:
        with pytest.raises(ProviderUnavailableError) as caught:
            session.resolve(ModelSelection("openrouter"), scope="one")
        assert caught.value.__cause__ is failure
        assert caught.value.provider == "openrouter"
        assert caught.value.model_id == "test/model"
        assert "fixture-secret" not in str(caught.value)
        assert resources[0].exits == resources[0].async_exits == 1
    assert resources[0].exits == resources[0].async_exits == 1
    assert not clients


OVERRIDE_CONFIG = """
[models."m"]
provider = "openrouter"
reasoning_effort = "high"

[agents.executor]
model = "m"
[agents.executor.models."m"]

[agents.hook]
model = "m"
[agents.hook.models."m"]
"""


def test_model_params_overrides_change_only_the_named_profile_entry(tmp_path):
    path = tmp_path / "agents.toml"
    path.write_text(OVERRIDE_CONFIG, encoding="utf-8")

    provider = ModelProvider(
        path, model_params_overrides={"hook": {"m": {"reasoning_effort": "low"}}},
    )

    assert provider.describe(ModelSelection("hook")).parameters == {"reasoning_effort": "low"}
    assert provider.describe(ModelSelection("executor")).parameters == {"reasoning_effort": "high"}
    # The unmodified source is unchanged and a second provider is unaffected.
    assert ModelProvider(path).describe(ModelSelection("hook")).parameters == {"reasoning_effort": "high"}


def test_model_params_overrides_can_unset_inherited_parameters(tmp_path):
    path = tmp_path / "agents.toml"
    path.write_text(OVERRIDE_CONFIG, encoding="utf-8")

    provider = ModelProvider(
        path, model_params_overrides={"executor": {"m": {"unset": ["reasoning_effort"]}}},
    )

    assert provider.describe(ModelSelection("executor")).parameters == {}


@pytest.mark.parametrize("overrides", [
    {"missing": {"m": {"reasoning_effort": "low"}}},
    {"hook": {"missing": {"reasoning_effort": "low"}}},
    {"hook": {"m": {"unset": ["not_set"]}}},
    {"hook": {"m": {"max_tokens": 5}}},
    {"hook": {"m": {"provider": "bedrock"}}},
])
def test_invalid_model_params_overrides_are_rejected(tmp_path, overrides):
    path = tmp_path / "agents.toml"
    path.write_text(OVERRIDE_CONFIG, encoding="utf-8")

    with pytest.raises(ProviderConfigurationError):
        ModelProvider(path, model_params_overrides=overrides)
