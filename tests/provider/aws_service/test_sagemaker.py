import base64
import io
import json
from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.messages.tool import ToolCall
from langchain_core.tools import tool

import provider.aws_service.sagemaker as sagemaker_module
from provider.aws_service.sagemaker import (
    SagemakerOpenAIContentHandler,
    create_sagemaker_chat_model,
    create_sagemaker_client,
)
from provider.aws_service.settings import AWSSettings


class FakeSession:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def client(self, service: str, **kwargs: Any) -> object:
        self.calls.append((service, kwargs))
        return {"service": service}


class FakeInvokeClient:
    """Stub sagemaker-runtime client that echoes back a canned response body."""

    def __init__(self, response_body: dict[str, Any]) -> None:
        self.response_body = response_body
        self.invocations: list[dict[str, Any]] = []

    def invoke_endpoint(self, **kwargs: Any) -> dict[str, Any]:
        self.invocations.append(kwargs)
        body = json.dumps(self.response_body).encode("utf-8")
        return {"Body": io.BytesIO(body)}


def test_constructs_sagemaker_runtime_client() -> None:
    session = FakeSession()
    settings = AWSSettings(sagemaker_runtime_region="us-east-1")

    runtime = create_sagemaker_client(settings, session=session)

    assert runtime == {"service": "sagemaker-runtime"}
    service, arguments = session.calls[0]
    assert service == "sagemaker-runtime"
    assert arguments["region_name"] == "us-east-1"


def test_content_handler_transforms_text_only_string_content() -> None:
    handler = SagemakerOpenAIContentHandler()

    body = handler.transform_input(
        [{"role": "user", "content": "hello"}], {}
    )

    payload = json.loads(body.decode("utf-8"))
    assert payload["messages"] == [{"role": "user", "content": "hello"}]
    assert payload["max_tokens"] == 1024
    assert payload["temperature"] == 0.2
    assert payload["chat_template_kwargs"] == {"enable_thinking": False}


def test_content_handler_converts_image_and_text_blocks() -> None:
    handler = SagemakerOpenAIContentHandler()
    encoded = base64.b64encode(b"fake-image-bytes").decode("ascii")
    content = [
        {"type": "text", "text": "What is the company name?"},
        {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": encoded,
            },
        },
    ]

    body = handler.transform_input(
        [{"role": "user", "content": content}],
        {"max_tokens": 512, "temperature": 0.0},
    )

    payload = json.loads(body.decode("utf-8"))
    assert payload["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "What is the company name?"},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
                },
            ],
        }
    ]
    assert payload["max_tokens"] == 512
    assert payload["temperature"] == 0.0


def test_content_handler_rejects_unsupported_block_type() -> None:
    handler = SagemakerOpenAIContentHandler()

    with pytest.raises(ValueError, match="Unsupported content block type"):
        handler.transform_input(
            [{"role": "user", "content": [{"type": "file", "base64": "..."}]}], {}
        )


def test_content_handler_rejects_unsupported_image_source_type() -> None:
    handler = SagemakerOpenAIContentHandler()

    with pytest.raises(ValueError, match="Unsupported image source type"):
        handler.transform_input(
            [
                {
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "url", "data": "x"}}
                    ],
                }
            ],
            {},
        )


def test_content_handler_parses_response_into_ai_message() -> None:
    handler = SagemakerOpenAIContentHandler()
    body = io.BytesIO(
        json.dumps(
            {"choices": [{"message": {"content": "Acme Corp"}}]}
        ).encode("utf-8")
    )

    message = handler.transform_output(body)

    assert message == AIMessage(content="Acme Corp")


def test_content_handler_reports_unexpected_response_shape() -> None:
    handler = SagemakerOpenAIContentHandler()
    body = io.BytesIO(json.dumps({"unexpected": "shape"}).encode("utf-8"))

    with pytest.raises(ValueError, match="Unexpected SageMaker endpoint response shape"):
        handler.transform_output(body)


def test_create_sagemaker_chat_model_invokes_through_stubbed_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_client = FakeInvokeClient(
        {"choices": [{"message": {"content": "Acme Corp"}}]}
    )
    monkeypatch.setattr(
        sagemaker_module, "load_aws_settings", lambda: AWSSettings()
    )

    model = create_sagemaker_chat_model(
        endpoint_name="sm-endpoint-6a8608cf", client=fake_client
    )
    result = model.invoke([HumanMessage(content="What is the company name?")])

    assert isinstance(result, AIMessage)
    assert result.content == "Acme Corp"
    assert fake_client.invocations[0]["EndpointName"] == (
        "sm-endpoint-6a8608cf"
    )


class QueueInvokeClient:
    """Stub sagemaker-runtime client that returns queued response bodies."""

    def __init__(self, response_bodies: list[dict[str, Any]]) -> None:
        self.response_bodies = list(response_bodies)
        self.invocations: list[dict[str, Any]] = []

    def invoke_endpoint(self, **kwargs: Any) -> dict[str, Any]:
        self.invocations.append(kwargs)
        body = json.dumps(self.response_bodies.pop(0)).encode("utf-8")
        return {"Body": io.BytesIO(body)}


def _request_payload(client: QueueInvokeClient, index: int) -> dict[str, Any]:
    return json.loads(client.invocations[index]["Body"].decode("utf-8"))


@tool("record_fields")
def record_fields(company_name: str) -> str:
    """Record the extracted company name."""

    return company_name


def test_bind_tools_sends_openai_function_schema() -> None:
    client = QueueInvokeClient(
        [{"choices": [{"message": {"content": "done"}}]}]
    )
    model = create_sagemaker_chat_model(endpoint_name="sm-endpoint", client=client)

    model.bind_tools([record_fields]).invoke(
        [HumanMessage(content="hi")]
    )

    payload = _request_payload(client, 0)
    assert payload["tools"][0]["type"] == "function"
    assert payload["tools"][0]["function"]["name"] == "record_fields"
    assert "company_name" in payload["tools"][0]["function"]["parameters"]["properties"]


def test_bind_tools_formats_named_tool_choice() -> None:
    client = QueueInvokeClient(
        [{"choices": [{"message": {"content": "done"}}]}]
    )
    model = create_sagemaker_chat_model(endpoint_name="sm-endpoint", client=client)

    model.bind_tools([record_fields], tool_choice="record_fields").invoke(
        [HumanMessage(content="hi")]
    )

    payload = _request_payload(client, 0)
    assert payload["tool_choice"] == {
        "type": "function",
        "function": {"name": "record_fields"},
    }


def test_model_parses_tool_calls_from_response() -> None:
    client = QueueInvokeClient(
        [
            {
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "function": {
                                        "name": "record_fields",
                                        "arguments": '{"company_name": "Acme Corp"}',
                                    },
                                }
                            ],
                        }
                    }
                ]
            }
        ]
    )
    model = create_sagemaker_chat_model(endpoint_name="sm-endpoint", client=client)

    result = model.bind_tools([record_fields]).invoke(
        [HumanMessage(content="Extract fields.")]
    )

    assert len(result.tool_calls) == 1
    assert result.tool_calls[0]["name"] == "record_fields"
    assert result.tool_calls[0]["args"] == {"company_name": "Acme Corp"}
    assert result.tool_calls[0]["id"] == "call_1"


def test_tool_loop_serializes_image_tool_calls_and_tool_results() -> None:
    encoded = base64.b64encode(b"fake-image-bytes").decode("ascii")
    client = QueueInvokeClient(
        [{"choices": [{"message": {"content": "Acme Corp"}}]}]
    )
    model = create_sagemaker_chat_model(endpoint_name="sm-endpoint", client=client)

    messages = [
        HumanMessage(
            content=[
                {"type": "text", "text": "Read the paystub."},
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": encoded,
                    },
                },
            ]
        ),
        AIMessage(
            content="",
            tool_calls=[
                ToolCall(name="record_fields", args={"company_name": "Acme"}, id="call_1")
            ],
        ),
        ToolMessage(content="Acme", tool_call_id="call_1"),
    ]

    result = model.bind_tools([record_fields]).invoke(messages)

    payload = _request_payload(client, 0)
    user_message, assistant_message, tool_message = payload["messages"]
    assert user_message["content"][1] == {
        "type": "image_url",
        "image_url": {"url": f"data:image/jpeg;base64,{encoded}"},
    }
    assert assistant_message["role"] == "assistant"
    assert assistant_message["tool_calls"][0]["id"] == "call_1"
    assert assistant_message["tool_calls"][0]["function"]["name"] == "record_fields"
    assert json.loads(
        assistant_message["tool_calls"][0]["function"]["arguments"]
    ) == {"company_name": "Acme"}
    assert tool_message["role"] == "tool"
    assert tool_message["tool_call_id"] == "call_1"
    assert result.content == "Acme Corp"

