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
from provider import ProviderInvocationError


def _message_to_stream_events(message: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert a complete OpenAI-style message into SSE delta "PayloadPart" events.

    Mirrors how a real vLLM endpoint streams a response, so stub clients can
    reuse the same `{"choices": [{"message": ...}]}` fixtures already written
    for the non-streaming path.
    """

    chunks: list[dict[str, Any]] = []
    content = message.get("content")
    if content:
        chunks.append({"choices": [{"delta": {"content": content}}]})
    for index, call in enumerate(message.get("tool_calls") or []):
        function = call["function"]
        chunks.append(
            {
                "choices": [
                    {
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": index,
                                    "id": call.get("id"),
                                    "function": {
                                        "name": function["name"],
                                        "arguments": function["arguments"],
                                    },
                                }
                            ]
                        }
                    }
                ]
            }
        )
    lines = [f"data: {json.dumps(chunk)}\n\n".encode("utf-8") for chunk in chunks]
    lines.append(b"data: [DONE]\n\n")
    return [{"PayloadPart": {"Bytes": line}} for line in lines]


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

    def invoke_endpoint_with_response_stream(self, **kwargs: Any) -> dict[str, Any]:
        self.invocations.append(kwargs)
        message = self.response_body["choices"][0]["message"]
        return {"Body": _message_to_stream_events(message)}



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


def test_content_handler_keeps_reasoning_as_a_reasoning_block() -> None:
    handler = SagemakerOpenAIContentHandler()
    body = io.BytesIO(
        json.dumps(
            {"choices": [{"message": {"content": "Acme Corp", "reasoning": "Find the name."}}]}
        ).encode("utf-8")
    )

    message = handler.transform_output(body)

    assert message.content == [
        {"type": "reasoning_content", "reasoning_content": {"text": "Find the name.", "signature": ""}},
        {"type": "text", "text": "Acme Corp"},
    ]


def test_reasoning_blocks_are_not_sent_back_to_the_model() -> None:
    prompt = sagemaker_module._to_openai_messages([
        AIMessage(content=[
            {"type": "reasoning_content", "reasoning_content": {"text": "Find the name.", "signature": ""}},
            {"type": "text", "text": "Acme Corp"},
        ]),
        AIMessage(content=[
            {"type": "reasoning_content", "reasoning_content": {"text": "Only thinking.", "signature": ""}},
        ]),
    ])

    payload = json.loads(SagemakerOpenAIContentHandler().transform_input(prompt, {}))

    assert [message["content"] for message in payload["messages"]] == [
        [{"type": "text", "text": "Acme Corp"}],
        "",
    ]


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


def test_nonstreaming_invocation_preserves_output_and_closes_response_body() -> None:
    body = io.BytesIO(json.dumps({
        "choices": [{"message": {"content": "done STOP ignored"}}],
    }).encode("utf-8"))

    class Client:
        def invoke_endpoint(self, **kwargs):
            return {"Body": body}

    model = create_sagemaker_chat_model(
        endpoint_name="endpoint", client=Client(), streaming=False,
    )
    assert model.invoke("Work.", stop=[" STOP"]).content == "done"
    assert body.closed


def test_nonstreaming_sdk_failure_is_not_wrapped_in_an_untyped_value_error() -> None:
    from botocore.exceptions import NoCredentialsError

    failure = NoCredentialsError()

    class Client:
        def invoke_endpoint(self, **kwargs):
            raise failure

    model = create_sagemaker_chat_model(
        endpoint_name="endpoint", client=Client(), streaming=False,
    )
    with pytest.raises(ProviderInvocationError) as caught:
        model.invoke("Work.")
    assert caught.value.__cause__ is failure
    assert caught.value.model_id == "endpoint"
    assert caught.value.retryable is False


class QueueInvokeClient:
    """Stub sagemaker-runtime client that returns queued response bodies."""

    def __init__(self, response_bodies: list[dict[str, Any]]) -> None:
        self.response_bodies = list(response_bodies)
        self.invocations: list[dict[str, Any]] = []

    def invoke_endpoint(self, **kwargs: Any) -> dict[str, Any]:
        self.invocations.append(kwargs)
        body = json.dumps(self.response_bodies.pop(0)).encode("utf-8")
        return {"Body": io.BytesIO(body)}

    def invoke_endpoint_with_response_stream(self, **kwargs: Any) -> dict[str, Any]:
        self.invocations.append(kwargs)
        message = self.response_bodies.pop(0)["choices"][0]["message"]
        return {"Body": _message_to_stream_events(message)}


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


def test_to_openai_messages_relocates_tool_result_images_to_a_user_turn() -> None:
    """Some vLLM chat templates reject an image inside a "tool" role message."""

    encoded = base64.b64encode(b"fake-image-bytes").decode("ascii")
    messages = [
        HumanMessage(content="Read the paystub."),
        AIMessage(
            content="",
            tool_calls=[
                ToolCall(name="read_request_document", args={"relative_path": "a.jpg"}, id="call_1")
            ],
        ),
        ToolMessage(
            content=[
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": "image/jpeg",
                        "data": encoded,
                    },
                }
            ],
            tool_call_id="call_1",
        ),
    ]

    converted = sagemaker_module._to_openai_messages(messages)

    assert [entry["role"] for entry in converted] == ["user", "assistant", "tool", "user"]
    tool_entry, image_entry = converted[2], converted[3]
    assert tool_entry["content"] == "Image content follows in the next message."
    assert image_entry["content"] == [
        {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/jpeg", "data": encoded},
        }
    ]


def test_to_openai_messages_keeps_non_image_tool_results_unchanged() -> None:
    messages = [ToolMessage(content="42", tool_call_id="call_1")]

    converted = sagemaker_module._to_openai_messages(messages)

    assert converted == [{"role": "tool", "tool_call_id": "call_1", "content": "42"}]


def test_content_handler_requests_streaming_by_default() -> None:
    handler = SagemakerOpenAIContentHandler()

    body = handler.transform_input([{"role": "user", "content": "hi"}], {})

    assert json.loads(body.decode("utf-8"))["stream"] is True
    assert json.loads(body.decode("utf-8"))["stream_options"] == {"include_usage": True}


def test_content_handler_omits_stream_flag_when_disabled() -> None:
    handler = SagemakerOpenAIContentHandler(streaming=False)

    body = handler.transform_input([{"role": "user", "content": "hi"}], {})

    assert "stream" not in json.loads(body.decode("utf-8"))
    assert "stream_options" not in json.loads(body.decode("utf-8"))


class RawEventStreamClient:
    """Stub client returning pre-built streamed "PayloadPart" events."""

    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events
        self.invocations: list[dict[str, Any]] = []

    def invoke_endpoint_with_response_stream(self, **kwargs: Any) -> dict[str, Any]:
        self.invocations.append(kwargs)
        return {"Body": self.events}


def _sse_event(payload: dict[str, Any]) -> dict[str, Any]:
    return {"PayloadPart": {"Bytes": f"data: {json.dumps(payload)}\n\n".encode()}}


@pytest.mark.parametrize(
    ("thinking", "expected"),
    [
        (
            True,
            [
                {"type": "reasoning_content", "reasoning_content": {"text": "Find the name.", "signature": ""}, "index": 0},
                {"type": "text", "text": "Acme Corp", "index": 1},
            ],
        ),
        (False, "Acme Corp"),
    ],
)
def test_streaming_keeps_reasoning_only_when_thinking_is_enabled(thinking: bool, expected: Any) -> None:
    client = RawEventStreamClient(
        [
            _sse_event({"choices": [{"delta": {"reasoning": "Find"}}]}),
            _sse_event({"choices": [{"delta": {"reasoning": " the name."}}]}),
            _sse_event({"choices": [{"delta": {"content": "Acme"}}]}),
            _sse_event({"choices": [{"delta": {"content": " Corp"}}]}),
            {"PayloadPart": {"Bytes": b"data: [DONE]\n\n"}},
        ]
    )
    model = create_sagemaker_chat_model(
        endpoint_name="sm-endpoint", client=client, model_kwargs={"enable_thinking": thinking},
    )

    result = model.invoke([HumanMessage(content="hi")])

    assert result.content == expected


def test_streaming_merges_incremental_content_chunks() -> None:
    client = RawEventStreamClient(
        [
            _sse_event({"choices": [{"delta": {"content": "Acme"}}]}),
            _sse_event({"choices": [{"delta": {"content": " Corp"}}]}),
            {"PayloadPart": {"Bytes": b"data: [DONE]\n\n"}},
        ]
    )
    model = create_sagemaker_chat_model(endpoint_name="sm-endpoint", client=client)

    result = model.invoke([HumanMessage(content="hi")])

    assert result.content == "Acme Corp"


@pytest.mark.parametrize("streaming", [False, True])
def test_complete_and_usage_only_streams_preserve_normalized_cache_usage(streaming):
    usage = {
        "prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120,
        "prompt_tokens_details": {"cached_tokens": 40, "cache_write_tokens": 10},
    }
    client = (
        RawEventStreamClient([
            _sse_event({"choices": [{"delta": {"content": "done"}}]}),
            _sse_event({"choices": [], "usage": usage}),
            {"PayloadPart": {"Bytes": b"data: [DONE]\n\n"}},
        ]) if streaming else FakeInvokeClient({
            "choices": [{"message": {"content": "done"}}], "usage": usage,
        })
    )
    model = create_sagemaker_chat_model(
        endpoint_name="sm-endpoint", client=client, streaming=streaming,
    )
    if streaming:
        chunks = list(model.stream("Work."))
        assert sum("model_usage" in chunk.response_metadata for chunk in chunks) == 1
        message = chunks[0]
        for chunk in chunks[1:]:
            message += chunk
    else:
        message = model.invoke("Work.")

    assert message.content == "done"
    assert message.response_metadata["model_usage"] == {
        "input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
        "cache_read_tokens": 40, "cache_write_tokens": 10,
    }
    assert message.usage_metadata == {
        "input_tokens": 100, "output_tokens": 20, "total_tokens": 120,
        "input_token_details": {"cache_read": 40, "cache_creation": 10},
    }


def test_streaming_merges_tool_call_argument_fragments_without_content() -> None:
    # A pure tool-call response has no text content in any delta, which the
    # upstream ChatSagemakerEndpoint._stream would otherwise drop entirely.
    client = RawEventStreamClient(
        [
            _sse_event(
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "id": "call_1",
                                        "function": {
                                            "name": "record_fields",
                                            "arguments": '{"company_name": "Ac',
                                        },
                                    }
                                ]
                            }
                        }
                    ]
                }
            ),
            _sse_event(
                {
                    "choices": [
                        {
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "function": {"arguments": 'me Corp"}'},
                                    }
                                ]
                            }
                        }
                    ]
                }
            ),
            {"PayloadPart": {"Bytes": b"data: [DONE]\n\n"}},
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
