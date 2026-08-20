import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from openai_codex import ImageInput, TextInput
from pydantic import BaseModel

import codex.model as model_module
from codex import CodexAppServerChatModel, CodexProviderError
from model_errors import MalformedModelOutputError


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
        "metrics": {"latencyMs": 250},
    }
    client = FakeCodex.instances[0]
    assert client.thread_arguments["ephemeral"] is True
    assert client.thread_arguments["sandbox"].value == "read-only"
    assert client.thread_arguments["approval_mode"].value == "deny_all"
    assert "Review the supplied evidence." in client.prompt


def test_app_server_records_task_scoped_benchmark_metrics() -> None:
    model = CodexAppServerChatModel()

    with model.track_task("ACC1"):
        model.invoke("Review the supplied evidence.")

    metrics = model.benchmark_task_metrics()["ACC1"]
    assert metrics["model_call_count"] == 1
    assert metrics["input_tokens"] == 10
    assert metrics["output_tokens"] == 4
    assert metrics["total_tokens"] == 14
    assert metrics["cache_read_tokens"] == 3
    assert metrics["model_latency_ms"] == 250
    assert metrics["execution_time_seconds"] >= 0


def test_app_server_ignores_windows_temp_cleanup_errors(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    arguments: dict[str, Any] = {}

    class FakeTemporaryDirectory:
        def __init__(self, **kwargs: Any) -> None:
            arguments.update(kwargs)

        def __enter__(self) -> str:
            return str(tmp_path)

        def __exit__(self, *args: Any) -> None:
            return None

    monkeypatch.setattr(
        model_module,
        "TemporaryDirectory",
        FakeTemporaryDirectory,
    )

    CodexAppServerChatModel().invoke("Review the supplied evidence.")

    assert arguments == {
        "prefix": "policy-codex-provider-",
        "ignore_cleanup_errors": True,
    }


def test_app_server_exposes_stable_harness_profile_key() -> None:
    model = CodexAppServerChatModel()

    assert model._get_ls_params() == {
        "ls_provider": "codex-app-server",
        "ls_model_name": "subscription-default",
        "ls_model_type": "chat",
    }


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
                "arguments": {"reference": "case.md"},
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
    schema = FakeCodex.instances[0].run_arguments["output_schema"]
    assert schema["properties"]["tool_calls"]["items"]["properties"][
        "arguments"
    ]["type"] == "object"


def test_legacy_string_tool_arguments_remain_supported() -> None:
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
            "parameters": {"type": "object", "properties": {}},
        },
    }

    response = CodexAppServerChatModel().bind_tools([tool]).invoke("Use lookup.")

    assert response.tool_calls[0]["args"] == {"reference": "case.md"}


def test_strict_schema_uses_nullable_placeholders_for_optional_arguments(
) -> None:
    FakeCodex.result_document = {
        "content": "",
        "tool_calls": [{"name": "lookup", "arguments": {"query": None}}],
    }
    tool = {
        "type": "function",
        "function": {
            "name": "lookup",
            "description": "Read one reference.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "minLength": 1,
                    }
                },
            },
        },
    }

    response = CodexAppServerChatModel().bind_tools([tool]).invoke("Use lookup.")

    schema = FakeCodex.instances[0].run_arguments["output_schema"]
    arguments_schema = schema["properties"]["tool_calls"]["items"][
        "properties"
    ]["arguments"]
    assert arguments_schema["required"] == ["query"]
    assert arguments_schema["additionalProperties"] is False
    assert "minLength" not in arguments_schema["properties"]["query"][
        "anyOf"
    ][0]
    assert response.tool_calls[0]["args"] == {}


def test_malformed_tool_arguments_have_a_retryable_error_type() -> None:
    FakeCodex.result_document = {
        "content": "",
        "tool_calls": [
            {
                "name": "lookup",
                "arguments": (
                    '{"email":"alice@example.com" '
                    '"card":"1234567890123456"}'
                ),
            }
        ],
    }
    tool = {
        "type": "function",
        "function": {
            "name": "lookup",
            "description": "Read one reference.",
            "parameters": {"type": "object", "properties": {}},
        },
    }

    with pytest.raises(MalformedModelOutputError) as caught:
        CodexAppServerChatModel().bind_tools([tool]).invoke("Use lookup.")

    assert isinstance(caught.value, CodexProviderError)
    message = str(caught.value)
    assert "line 1, column" in message
    assert "redacted excerpt" in message
    assert "alice@example.com" not in message
    assert "1234567890123456" not in message
    assert len(message) < 400


def test_image_blocks_use_native_app_server_inputs() -> None:
    model = CodexAppServerChatModel()
    image_data = "YWJj"

    model.invoke(
        [
            ToolMessage(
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

    with pytest.raises(CodexProviderError, match="codex-login"):
        model.invoke("Hello")

    assert FakeCodex.instances[0].closed is True


def test_close_stops_reused_app_server() -> None:
    model = CodexAppServerChatModel()
    model.invoke("First turn")
    model.invoke("Second turn")

    assert len(FakeCodex.instances) == 1
    model.close()
    assert FakeCodex.instances[0].closed is True


def test_app_server_allows_parallel_turns_on_one_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    barrier = threading.Barrier(2)
    original_run = FakeThread.run

    def synchronized_run(
        self: FakeThread,
        prompt: str,
        **kwargs: Any,
    ) -> Any:
        barrier.wait(timeout=1)
        return original_run(self, prompt, **kwargs)

    monkeypatch.setattr(FakeThread, "run", synchronized_run)
    model = CodexAppServerChatModel()

    with ThreadPoolExecutor(max_workers=2) as executor:
        responses = list(executor.map(model.invoke, ["First", "Second"]))

    assert [response.content for response in responses] == ["Ready.", "Ready."]
    assert len(FakeCodex.instances) == 1
