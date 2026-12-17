"""Bedrock sender tests with a fake Converse client (no network)."""

import json

import pytest

from p2g.policy2knowledge.kg_extraction.bedrock import BedrockSender
from p2g.policy2knowledge.kg_extraction.protocol import Batch, Request


class FakeClient:
    def __init__(self, response: dict):
        self.response = response
        self.calls: list[dict] = []

    def converse(self, **arguments) -> dict:
        self.calls.append(arguments)
        return self.response


def tool_response(stop_reason: str = "tool_use") -> dict:
    return {
        "stopReason": stop_reason,
        "usage": {"inputTokens": 1000, "outputTokens": 100},
        "output": {"message": {"content": [{"toolUse": {"name": "submit", "input": {"ok": True}}}]}},
    }


def sender(monkeypatch: pytest.MonkeyPatch, response: dict, prices: bool = True) -> tuple[BedrockSender, FakeClient, list]:
    import provider.aws_service.bedrock as bedrock

    client = FakeClient(response)
    settings_seen: list = []

    def create(settings, **_):
        settings_seen.append(settings)
        return client

    monkeypatch.setattr(bedrock, "create_bedrock_client", create)
    return BedrockSender(
        model_id="model", max_tokens=1000, reasoning_effort="high",
        input_usd_per_mtok=2 if prices else None, output_usd_per_mtok=10 if prices else None,
    ), client, settings_seen


def request() -> Request:
    empty = Batch(conditions=[], rules=[], information=[], issues=[], relations=[])
    return Request(
        phase="extract", instructions="Do it.", source_lines=[], outline=[], units=[], focus=None,
        known_items=empty, failed_items=[], uncovered_lines=[], response_schema={"type": "object"},
    )


def test_converse_uses_forced_tool_no_retries_and_reports_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    send, client, settings = sender(monkeypatch, tool_response())
    reply = send(request())
    assert settings[0].max_attempts == 1
    call = client.calls[0]
    assert call["system"] == [{"text": "Do it."}]
    assert call["toolConfig"]["toolChoice"] == {"tool": {"name": "submit"}}
    assert call["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"] == {"json": {"type": "object"}}
    assert call["additionalModelRequestFields"] == {"output_config": {"effort": "high"}}
    context = json.loads(call["messages"][0]["content"][0]["text"])
    assert "instructions" not in context and "response_schema" not in context
    assert json.loads(reply.text) == {"ok": True}
    assert reply.cost_usd == pytest.approx(1000 * 2e-6 + 100 * 10e-6)
    assert reply.error is None


def test_truncated_output_is_billed_but_marked_unusable(monkeypatch: pytest.MonkeyPatch) -> None:
    send, _, _ = sender(monkeypatch, tool_response("max_tokens"))
    reply = send(request())
    assert reply.error and "max_tokens" in reply.error
    assert reply.text == "" and reply.cost_usd is not None


def test_cost_is_unknown_without_prices(monkeypatch: pytest.MonkeyPatch) -> None:
    send, _, _ = sender(monkeypatch, tool_response(), prices=False)
    reply = send(request())
    assert reply.input_tokens == 1000 and reply.cost_usd is None


def test_placeholder_wrapper_is_unwrapped_but_real_fields_are_not(monkeypatch: pytest.MonkeyPatch) -> None:
    wrapped = tool_response()
    wrapped["output"]["message"]["content"][0]["toolUse"]["input"] = {"$PARAMETER_NAME": {"ok": True}}
    send, _, _ = sender(monkeypatch, wrapped)
    schema_request = request().model_copy(update={"response_schema": {"type": "object", "properties": {"ok": {}}}})
    assert json.loads(send(schema_request).text) == {"ok": True}
    real = tool_response()
    real["output"]["message"]["content"][0]["toolUse"]["input"] = {"ok": {"nested": 1}}
    send, _, _ = sender(monkeypatch, real)
    assert json.loads(send(schema_request).text) == {"ok": {"nested": 1}}
    template = tool_response()
    template["output"]["message"]["content"][0]["toolUse"]["input"] = {
        "$FUNCTION_NAME": "submit", "$PARAMETER_NAME": "input", "$PARAMETER_VALUE": {"ok": True},
    }
    send, _, _ = sender(monkeypatch, template)
    assert json.loads(send(schema_request).text) == {"ok": True}
    as_text = tool_response()
    as_text["output"]["message"]["content"][0]["toolUse"]["input"] = {"$PARAMETER_VALUE": '{"ok": true}'}
    send, _, _ = sender(monkeypatch, as_text)
    assert json.loads(send(schema_request).text) == {"ok": True}
