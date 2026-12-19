"""Current Codex adapter behavior exercised with a fake SDK."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

pytest.importorskip("openai_codex")

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from openai_codex import ImageInput, TextInput, TransportClosedError
from pydantic import BaseModel

import provider.codex_provider.model as model_module
from provider import ModelProvider, ModelSpec, ProviderError, ProviderUnavailableError
from provider.codex_provider import CodexAppServerChatModel, CodexProviderError


class FakeThread:
    def __init__(self, owner: "FakeCodex") -> None:
        self.owner = owner

    def run(self, prompt: str, **kwargs: Any) -> Any:
        self.owner.prompt = prompt
        self.owner.run_arguments = kwargs
        return self.owner.result


class FakeCodex:
    result_document: dict[str, Any] = {
        "content": "Ready.",
        "tool_calls": [],
    }
    authenticated = True
    instances: list["FakeCodex"] = []

    def __init__(self, config: Any) -> None:
        self.config = config
        self.closed = False
        self.closed_event = Event()
        self.prompt = ""
        self.run_arguments: dict[str, Any] = {}
        self.thread_arguments: dict[str, Any] = {}
        total = SimpleNamespace(
            cached_input_tokens=3,
            input_tokens=10,
            output_tokens=4,
            total_tokens=14,
        )
        self.result = SimpleNamespace(
            id="turn_123",
            duration_ms=250,
            final_response=json.dumps(type(self).result_document),
            usage=SimpleNamespace(total=total),
        )
        type(self).instances.append(self)

    def account(self) -> Any:
        account = object() if type(self).authenticated else None
        return SimpleNamespace(
            account=account,
            requires_openai_auth=not type(self).authenticated,
        )

    def models(self) -> Any:
        return SimpleNamespace(
            data=[
                SimpleNamespace(
                    id="gpt-5.6-sol",
                    model="gpt-5.6-sol",
                    is_default=True,
                    default_reasoning_effort=SimpleNamespace(value="low"),
                )
            ]
        )

    def thread_start(self, **kwargs: Any) -> FakeThread:
        self.thread_arguments = kwargs
        return FakeThread(self)

    def close(self) -> None:
        self.closed = True
        self.closed_event.set()


@pytest.fixture(autouse=True)
def fake_codex(monkeypatch: pytest.MonkeyPatch) -> None:
    FakeCodex.instances = []
    FakeCodex.authenticated = True
    FakeCodex.result_document = {
        "content": "Ready.",
        "tool_calls": [],
    }
    monkeypatch.setattr(model_module, "Codex", FakeCodex)


def test_app_server_returns_chat_message_and_usage() -> None:
    model = CodexAppServerChatModel()

    response = model.invoke("Review the supplied evidence.")

    assert isinstance(response, AIMessage)
    assert response.content == "Ready."
    assert response.tool_calls == []
    assert response.usage_metadata == {
        "input_tokens": 10,
        "output_tokens": 4,
        "total_tokens": 14,
        "input_token_details": {"cache_read": 3},
    }
    assert response.response_metadata == {
        "provider": "codex-app-server",
        "model_name": "gpt-5.6-sol",
        "reasoning_effort": "low",
        "provider_response_id": "turn_123",
        "model_usage": {
            "input_tokens": 10, "output_tokens": 4, "total_tokens": 14,
            "cache_read_tokens": 3, "cache_write_tokens": 0, "model_latency_ms": 250,
        },
    }
    client = FakeCodex.instances[0]
    assert client.thread_arguments["ephemeral"] is True
    assert client.thread_arguments["sandbox"].value == "read-only"
    assert client.thread_arguments["approval_mode"].value == "deny_all"
    assert "Review the supplied evidence." in client.prompt


def test_app_server_exposes_stable_langchain_provider_identity() -> None:
    model = CodexAppServerChatModel()

    assert model._get_ls_params() == {
        "ls_provider": "codex-app-server",
        "ls_model_name": "subscription-default",
        "ls_model_type": "chat",
    }


@pytest.mark.parametrize("with_usage", [True, False])
@pytest.mark.parametrize("response,expected", [
    (None, "without a final response"),
    ('{"private": "sensitive-input"', "invalid JSON:.*line 1 column"),
    ("[]", "response must be a JSON object"),
    (json.dumps({"content": "", "tool_calls": [{
        "name": "lookup", "arguments": '{"private": "sensitive-input"',
    }]}), "invalid arguments for tool 'lookup':.*line 1 column"),
])
def test_rejected_response_preserves_usage_without_retry(response, expected, with_usage):
    model = CodexAppServerChatModel()
    client = model._get_client()
    client.result.final_response = response
    if not with_usage:
        client.result.usage = None
    try:
        with patch.object(FakeThread, "run", autospec=True, return_value=client.result) as run:
            with pytest.raises(CodexProviderError, match=expected) as caught:
                model.invoke("Test response accounting.")
        assert run.call_count == 1
        error = caught.value
        assert isinstance(error, ProviderError)
        assert error.provider_response_id == "turn_123"
        assert error.usage == ({
            "input_tokens": 10, "output_tokens": 4, "total_tokens": 14,
            "cache_read_tokens": 3, "cache_write_tokens": 0, "model_latency_ms": 250,
        } if with_usage else {"model_latency_ms": 250})
        assert error.response_id == "turn_123"
        assert error.provider == "codex"
        if with_usage:
            detached = error.usage
            detached["total_tokens"] = 0
            assert error.usage["total_tokens"] == 14
        assert "sensitive-input" not in str(error)
    finally:
        model.close()


def test_explicit_reasoning_effort_is_sent_and_recorded() -> None:
    model = CodexAppServerChatModel(
        model="gpt-5.6-sol",
        reasoning_effort="high",
    )

    response = model.invoke("Review the supplied evidence.")

    client = FakeCodex.instances[0]
    assert client.thread_arguments["config"] == {
        "web_search": "disabled",
        "model_reasoning_effort": "high",
    }
    assert response.response_metadata["reasoning_effort"] == "high"


def test_bound_tools_are_returned_without_execution() -> None:
    FakeCodex.result_document = {
        "content": "",
        "tool_calls": [
            {
                "name": "lookup",
                "arguments": json.dumps({"reference": "case.md"}),
            }
        ],
    }
    tool = {
        "type": "function",
        "function": {
            "name": "lookup",
            "description": "Read one reference.",
            "parameters": {
                "type": "object",
                "properties": {"reference": {"type": "string"}},
                "required": ["reference"],
            },
        },
    }

    response = CodexAppServerChatModel().bind_tools(
        [tool],
        tool_choice="any",
    ).invoke("Use the lookup tool.")

    assert response.tool_calls[0]["name"] == "lookup"
    assert response.tool_calls[0]["args"] == {"reference": "case.md"}
    assert response.tool_calls[0]["id"].startswith("call_")


@pytest.mark.parametrize("standard", [False, True])
def test_image_blocks_use_native_app_server_inputs(standard: bool) -> None:
    model = CodexAppServerChatModel()
    image_data = "YWJj"

    model.invoke(
        [
            HumanMessage(content_blocks=[{
                "type": "image", "mime_type": "image/jpeg", "base64": image_data,
            }]) if standard else ToolMessage(
                content=[
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": "image/jpeg",
                            "data": image_data,
                        },
                    }
                ],
                tool_call_id="read-image",
            )
        ]
    )

    turn_input = FakeCodex.instances[0].prompt
    assert isinstance(turn_input, list)
    assert isinstance(turn_input[0], TextInput)
    assert image_data not in turn_input[0].text
    assert isinstance(turn_input[1], ImageInput)
    assert turn_input[1].url == "data:image/jpeg;base64,YWJj"


def test_langchain_structured_output_uses_tool_contract() -> None:
    class Decision(BaseModel):
        outcome: str

    FakeCodex.result_document = {
        "content": "",
        "tool_calls": [
            {
                "name": "Decision",
                "arguments": json.dumps({"outcome": "approved"}),
            }
        ],
    }

    result = CodexAppServerChatModel().with_structured_output(Decision).invoke(
        "Choose an outcome."
    )

    assert result == Decision(outcome="approved")


def test_unauthenticated_app_server_reports_login_command() -> None:
    FakeCodex.authenticated = False
    model = CodexAppServerChatModel()

    with pytest.raises(ProviderUnavailableError, match="codex login"):
        model.invoke("Hello")

    assert FakeCodex.instances[0].closed is True


def test_close_stops_reused_app_server() -> None:
    model = CodexAppServerChatModel()
    model.invoke("First turn")
    model.invoke("Second turn")

    assert len(FakeCodex.instances) == 1
    directory = Path(FakeCodex.instances[0].thread_arguments["cwd"])
    assert directory.is_dir()
    model.close()
    assert FakeCodex.instances[0].closed is True
    assert not directory.exists()


def test_concurrent_session_scopes_retire_only_the_disconnected_client(monkeypatch, tmp_path):
    together = Barrier(2, timeout=5)
    release = Event()
    original = FakeThread.run

    def run(thread, prompt, **kwargs):
        if "disconnect" in prompt:
            together.wait()
            raise TransportClosedError("disconnected")
        if "overlap" in prompt:
            together.wait()
            assert release.wait(5)
        assert not thread.owner.closed
        return original(thread, prompt, **kwargs)

    monkeypatch.setattr(FakeThread, "run", run)
    spec = ModelSpec("codex", "gpt-5.6-sol", {})
    config = tmp_path / "agents.toml"
    config.write_text('[models."gpt-5.6-sol"]\nprovider = "codex"\n', encoding="utf-8")
    with ModelProvider(config).open() as session:
        first = session.resolve(spec, scope="agent")
        second = session.resolve(spec, scope="simulator")
        with ThreadPoolExecutor(max_workers=2) as workers:
            failed = workers.submit(first.model.invoke, "disconnect")
            healthy = workers.submit(second.model.invoke, "overlap")
            try:
                with pytest.raises(CodexProviderError):
                    failed.result(timeout=8)
            finally:
                release.set()
            assert healthy.result(timeout=8).text == "Ready."
        assert first.usage["input_tokens"] == 0
        assert second.usage["input_tokens"] == 10
        assert first.model.invoke("Retry").text == "Ready."
        assert first.usage["input_tokens"] == second.usage["input_tokens"] == 10
        assert len(FakeCodex.instances) == 2
        assert sum(client.closed for client in FakeCodex.instances) == 1
    assert all(client.closed for client in FakeCodex.instances)


@pytest.mark.parametrize("transport_error", [False, True])
def test_request_deadline_closes_transport_and_next_call_uses_fresh_client(monkeypatch, transport_error):
    """A stalled request cannot hold a worker forever or leave its closed client reusable."""
    original_run = FakeThread.run

    def stalled_run(self, prompt, **kwargs):
        assert self.owner.closed_event.wait(timeout=2), "Deadline did not close the transport."
        if transport_error:
            raise RuntimeError("Transport closed.")
        return self.owner.result

    monkeypatch.setattr(model_module, "REQUEST_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(FakeThread, "run", stalled_run)
    model = CodexAppServerChatModel()
    try:
        with pytest.raises(CodexProviderError, match="Codex request exceeded"):
            model.invoke("Test.")
        assert FakeCodex.instances[0].closed
        assert model._client is None
        monkeypatch.setattr(FakeThread, "run", original_run)
        monkeypatch.setattr(model_module, "REQUEST_TIMEOUT_SECONDS", 240)
        assert model.invoke("Retry.").text == "Ready."
        assert len(FakeCodex.instances) == 2
    finally:
        model.close()


@pytest.mark.parametrize("operation", ["invoke", "ainvoke", "stream", "astream"])
def test_sdk_request_failure_is_normalized_without_exposing_raw_text(monkeypatch, operation):
    import asyncio
    from openai_codex import TransportClosedError
    from provider import ProviderInvocationError

    failure = TransportClosedError("private-prompt fixture-secret")

    def fail(self, prompt, **kwargs):
        raise failure

    monkeypatch.setattr(FakeThread, "run", fail)
    model = CodexAppServerChatModel(model="gpt-5.6-sol")
    try:
        with pytest.raises(ProviderInvocationError) as caught:
            if operation == "invoke":
                model.invoke("Work.")
            elif operation == "stream":
                list(model.stream("Work."))
            else:
                async def request():
                    if operation == "ainvoke":
                        await model.ainvoke("Work.")
                    else:
                        return [chunk async for chunk in model.astream("Work.")]
                asyncio.run(request())
        assert caught.value.__cause__ is failure
        assert caught.value.provider == "codex"
        assert caught.value.model_id == "gpt-5.6-sol"
        assert caught.value.retryable is True
        assert "private-prompt" not in str(caught.value)
        assert "fixture-secret" not in str(caught.value)
    finally:
        model.close()


def test_unexpected_sdk_boundary_bug_is_not_classified_as_provider_failure(monkeypatch):
    failure = ValueError("Programming error")

    def fail(self, prompt, **kwargs):
        raise failure

    monkeypatch.setattr(FakeThread, "run", fail)
    model = CodexAppServerChatModel()
    try:
        with pytest.raises(ValueError) as caught:
            model.invoke("Work.")
        assert caught.value is failure
    finally:
        model.close()
