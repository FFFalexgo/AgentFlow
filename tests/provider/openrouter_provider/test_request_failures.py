"""Offline HTTP-level coverage of OpenRouter deadlines and provider retries."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter

import httpx
import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from provider.openrouter_provider import (
    BenchmarkChatOpenRouter,
    OpenRouterRequestError,
)
from provider.openrouter_provider import model as provider_module


def completion(*, finish="stop", error=None, tools=None):
    """Build an SDK-valid completion, including otherwise discarded fields."""
    choice = {
        "index": 0,
        "finish_reason": finish,
        "native_finish_reason": finish,
        "message": {"role": "assistant", "content": "done" if not tools else "",
                    "tool_calls": tools or []},
    }
    if error:
        choice["error"] = error
    return {
        "id": "gen-fixture", "model": "test/model", "created": 1,
        "object": "chat.completion", "system_fingerprint": None,
        "provider": "Cloudflare", "choices": [choice],
        "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
    }


@pytest.fixture
def http_model(monkeypatch):
    """Keep the real SDK and response hooks, replacing only HTTP transport."""
    client_type = httpx.AsyncClient
    models = []

    def make(handler):
        model = BenchmarkChatOpenRouter(model="test/model", api_key="fixture-secret")
        models.append(model)
        monkeypatch.setattr(provider_module.httpx, "AsyncClient", lambda **kwargs: client_type(
            **{**kwargs, "transport": httpx.MockTransport(handler)},
        ))
        return model

    yield make
    for model in models:
        model.client.__exit__(None, None, None)


@pytest.mark.parametrize("content", [None, "", "Your address has been updated."])
def test_raw_response_channels_survive_http_adapter_unchanged(http_model, content):
    payload = completion()
    payload["choices"][0]["message"].update({
        "content": content, "reasoning": "Private reasoning.",
        "reasoning_details": [{"type": "reasoning.text", "text": "Private reasoning."}],
    })
    payload["usage"]["cost"] = 0.001
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=payload)

    model = http_model(handler)
    result = model.invoke([
        HumanMessage(content="Confirmed."),
        AIMessage(content="", tool_calls=[dict(name="update_address", args={}, id="write")]),
        ToolMessage(content="Address updated.", tool_call_id="write"),
    ])

    assert len(requests) == 1
    assert requests[0]["stream"] is False
    assert requests[0]["messages"][-1] == {
        "role": "tool", "content": "Address updated.", "tool_call_id": "write",
    }
    assert result.content == (content or "")
    assert result.tool_calls == []
    assert result.additional_kwargs["reasoning_content"] == "Private reasoning."
    assert result.additional_kwargs["reasoning_details"] == payload["choices"][0]["message"]["reasoning_details"]
    assert result.response_metadata["id"] == "gen-fixture"
    assert result.response_metadata["finish_reason"] == "stop"
    assert result.response_metadata["cost"] == 0.001
    assert result.usage_metadata["total_tokens"] == 3


@pytest.mark.parametrize("identity,routing,choice,scoped,expected", [
    ("google/gemma-4-26b-a4b-it", {"only": ["Cloudflare"]}, "any", True, "auto"),
    ("google/gemma-4-26b-a4b-it", {"order": ["Cloudflare"], "allow_fallbacks": False}, "required", True, "auto"),
    ("google/gemma-4-26b-a4b-it", {"only": ["Cloudflare"]}, "any", False, "required"),
    ("other/model", {"only": ["Cloudflare"]}, "any", True, "required"),
    ("google/gemma-4-26b-a4b-it", {"only": ["Cloudflare", "Other"]}, "any", True, "required"),
    ("google/gemma-4-26b-a4b-it", {"order": ["Cloudflare"]}, "any", True, "required"),
    ("google/gemma-4-26b-a4b-it", None, "any", True, "required"),
    ("google/gemma-4-26b-a4b-it", {"only": ["Cloudflare"]}, "none", True, "none"),
    ("google/gemma-4-26b-a4b-it", {"only": ["Cloudflare"]}, "lookup", True,
     {"type": "function", "function": {"name": "lookup"}}),
])
def test_gemma_cloudflare_node_tool_choice(http_model, identity, routing, choice, scoped, expected):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=completion())

    model = http_model(handler)
    model.model_name = identity
    model.openrouter_provider = routing
    tool = {"type": "function", "function": {
        "name": "lookup", "description": "Read a status.",
        "parameters": {"type": "object", "properties": {}},
    }}
    with model.node_scope("case/node") if scoped else nullcontext():
        model.bind_tools([tool], tool_choice=choice).invoke("Read the status.")

    assert len(requests) == 1
    assert requests[0]["tool_choice"] == expected
    assert requests[0]["tools"] == [tool]
    assert requests[0].get("provider") == routing


@pytest.mark.parametrize("payload", [
    completion(finish="error"),
    completion(error={"code": 500, "message": "temporary failure"}),
    {"error": {"code": 500, "message": "temporary failure"}},
    {},
])
def test_error_response_is_retried_before_becoming_a_message(http_model, payload, caplog):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=payload if len(requests) == 1 else completion())

    model = http_model(handler)
    with model.node_scope("case/node"):
        result = model.invoke("hello")
    assert result.content == "done"
    assert result.response_metadata["provider"] == "Cloudflare"
    assert len(requests) == 2 and requests[0] == requests[1]
    events = [json.loads(record.message.split(": ", 1)[1]) for record in caplog.records
              if record.name == provider_module.__name__]
    assert len(events) == 1
    event = events[0]
    assert event["will_retry"] is True
    assert event["provider_retries_used"] == 0
    assert event["timeout_seconds"] == 240
    if "usage" in payload:
        assert event["usage"]["total_tokens"] == 3


@pytest.mark.parametrize("status,delay", [(503, 1), (429, 60)])
def test_repeated_http_failure_has_exactly_two_retries_and_redacted_log(http_model, caplog, monkeypatch, status, delay):
    requests = []
    delays = []

    async def record_delay(seconds):
        delays.append(seconds)

    monkeypatch.setattr(provider_module.asyncio, "sleep", record_delay)

    def handler(request):
        requests.append(request)
        return httpx.Response(status, headers={"x-request-id": "request-fixture"}, json={
            "id": "gen-error", "error": {
                "code": status, "message": "fixture-secret Bearer hidden-token api_key=hidden-key",
                "metadata": {"provider_name": "Cloudflare", "error_type": "provider_error",
                             "provider_code": "upstream_timeout", "raw": "private body"},
            },
        })

    model = http_model(handler)
    with model.node_scope("case/node"):
        with pytest.raises(OpenRouterRequestError, match="Retries used: 2/2") as caught:
            model.invoke("private prompt")
    assert len(requests) == 3  # The SDK must not add its own 5xx retries.
    assert delays == [delay, delay]
    events = [json.loads(line) for line in str(caught.value).splitlines()[1:]]
    assert len(events) == 3
    assert caught.value.retryable is False
    assert [event["will_retry"] for event in events] == [True, True, False]
    assert [event["provider_retries_used"] for event in events] == [0, 1, 2]
    assert [event["retry_delay_seconds"] for event in events] == [delay, delay, 0]
    assert events[-1]["request_id"] == "request-fixture"
    assert events[-1]["generation_id"] == "gen-error"
    assert events[-1]["provider_code"] == "upstream_timeout"
    assert events[-1]["error_type"] == "provider_error"
    for value in ("fixture-secret", "hidden-token", "hidden-key", "private body", "private prompt"):
        assert value not in str(caught.value) + caplog.text


@pytest.mark.parametrize("status", [400, 401, 402, 403, 422])
@pytest.mark.parametrize("embedded", [False, True])
def test_permanent_request_failure_is_not_retried(http_model, status, embedded):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200 if embedded else status, json={
            "error": {"code": status, "message": "rejected"},
        })

    with pytest.raises(OpenRouterRequestError):
        http_model(handler).invoke("hello")
    assert len(requests) == 1


@pytest.mark.parametrize("failure,delay", [
    ("rate_limit", 60), ("embedded_rate_limit", 60),
    ("rate_limit_without_code", 60), ("connection", 1), ("read_timeout", 1),
])
def test_transient_transport_and_rate_limit_failures_recover(http_model, monkeypatch, failure, delay):
    requests = []
    delays = []

    async def record_delay(seconds):
        delays.append(seconds)

    monkeypatch.setattr(provider_module.asyncio, "sleep", record_delay)

    def handler(request):
        requests.append(request)
        if len(requests) <= 2:
            if failure == "connection":
                raise httpx.ConnectError("connection failed")
            if failure == "read_timeout":
                raise httpx.ReadTimeout("read timed out")
            if failure == "rate_limit_without_code":
                return httpx.Response(429, json={"error": {"message": "rate limited"}})
            if failure == "embedded_rate_limit":
                return httpx.Response(200, json={"error": {"code": "429", "message": "rate limited"}})
            return httpx.Response(429, json={"error": {"code": 429, "message": "rate limited"}})
        return httpx.Response(200, json=completion())

    assert http_model(handler).invoke("hello").content == "done"
    assert len(requests) == 3
    assert delays == [delay, delay]


def test_total_deadline_cancels_even_while_response_keeps_arriving(http_model, monkeypatch):
    monkeypatch.setattr(provider_module, "REQUEST_TIMEOUT_SECONDS", 0.1)
    closed = []
    requests = []

    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            while True:
                await asyncio.sleep(0.01)
                yield b" "

        async def aclose(self):
            closed.append(True)

    def handler(request):
        requests.append(request)
        return httpx.Response(200, stream=SlowBody())

    started = perf_counter()
    with pytest.raises(OpenRouterRequestError, match="timeout"):
        http_model(handler).invoke("hello")
    assert len(requests) == len(closed) == 3
    assert perf_counter() - started < 4


def test_retry_budget_survives_success_and_ordinary_attempt_changes(http_model):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=completion(
            finish="stop" if len(requests) in {2, 4} else "error",
        ))

    model = http_model(handler)
    with model.node_scope("case/node"):
        assert model.invoke("first call").content == "done"
        assert model.invoke("second call").content == "done"
    with model.node_scope("case/node"):
        with pytest.raises(OpenRouterRequestError):
            model.invoke("ordinary retry")
    assert len(requests) == 5


@pytest.mark.parametrize("status,delay", [(500, 1), (429, 60)])
def test_cancelled_backoff_does_not_spend_node_retry(http_model, monkeypatch, status, delay):
    requests = []
    cancelled = False
    sleep = asyncio.sleep

    async def cancel_first_backoff(seconds):
        nonlocal cancelled
        if seconds == delay:
            if not cancelled:
                cancelled = True
                raise asyncio.CancelledError
            return
        await sleep(seconds)

    def handler(request):
        requests.append(request)
        if len(requests) == 4:
            return httpx.Response(200, json=completion())
        return httpx.Response(status, json={"error": {"code": status, "message": "retry"}})

    monkeypatch.setattr(provider_module.asyncio, "sleep", cancel_first_backoff)
    model = http_model(handler)
    with model.node_scope("case/node"):
        with pytest.raises(asyncio.CancelledError):
            model.invoke("cancelled call")
    with model.node_scope("case/node"):
        assert model.invoke("resumed call").content == "done"
    assert len(requests) == 4


def test_parallel_workers_and_nodes_have_independent_budgets(http_model):
    calls = {}

    def handler(request):
        key = json.loads(request.content)["messages"][0]["content"]
        calls[key] = calls.get(key, 0) + 1
        return httpx.Response(200, json=completion(finish="error" if calls[key] == 1 else "stop"))

    model = http_model(handler)

    def invoke(scope):
        with model.node_scope(scope):
            return model.invoke(scope).content

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert list(pool.map(invoke, ["case1/node1", "case1/node2", "case2/node1"])) == ["done"] * 3
    assert list(calls.values()) == [2, 2, 2]


def test_async_and_sync_invocations_inside_an_event_loop(http_model):
    model = http_model(lambda request: httpx.Response(200, json=completion()))

    async def run():
        assert (await model.ainvoke("async")).content == "done"
        assert model.invoke("sync").content == "done"

    asyncio.run(run())


@pytest.mark.parametrize("recover", [True, False])
def test_agentflow_retries_only_request_without_repeating_successful_tools(
    http_model, tmp_path, recover,
):
    from evaluator.agentflow import AgentFlow
    from evaluator.contracts import AgentRequest
    from evaluator.tools import EvaluatorTool
    from tests.executor.runtime_helpers import control, create_workspace, node

    _, package = create_workspace(tmp_path, entries=["check"], nodes={
        "check": node("process", node_control=control(error="retry", max_attempts=3)),
    })
    calls, requests = [], []
    side_effect = {"id": "action", "type": "function", "function": {
        "name": "side_effect", "arguments": "{}",
    }}
    submit = {"id": "result", "type": "function", "function": {
        "name": "Submit_Result_check", "arguments": json.dumps({"summary": "Done."}),
    }}

    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return httpx.Response(200, json=completion(finish="tool_calls", tools=[side_effect]))
        if len(requests) == 4 and recover:
            return httpx.Response(200, json=completion(finish="tool_calls", tools=[submit]))
        # Even a tool call attached to a failed response must never execute.
        return httpx.Response(200, json=completion(finish="error", tools=[side_effect]))

    def action() -> str:
        calls.append("executed")
        return "success"

    model = http_model(handler)
    agent = AgentFlow(package, model=model, profile_key="openrouter",
                      workspace_store_root=tmp_path / "runs")
    report = asyncio.run(agent.run(
        AgentRequest(task_id="task", execution_id="case", text="Perform the action."),
        [EvaluatorTool(name="side_effect", description="Perform the action.", func=action)],
    ))
    assert report.status == ("completed" if recover else "needs_review")
    assert calls == ["executed"]
    assert len(requests) == 4 and requests[1] == requests[2] == requests[3]
    history = json.loads(Path(report.artifacts["history"]).read_text())
    assert len(history["entries"]) == 1
    if not recover:
        assert report.diagnostics["retryable"] is False
        assert history["entries"][0]["errors"][0]["code"] == "provider_failure"
    assert not list(Path(report.artifacts["workspace"]).rglob("provider-errors.jsonl"))
    if recover:
        assert not history["entries"][0].get("errors")
        assert "retryable" not in report.diagnostics
    else:
        errors = history["entries"][0]["errors"]
        assert len(errors) == 1
        assert errors[0]["retryable"] is False
        assert errors[0]["message"].startswith("OpenRouter request failed.")
        events = [json.loads(line) for line in errors[0]["message"].splitlines()[1:]]
        assert len(events) == 3
        assert events[0]["finish_reason"] == "error"
        assert events[0]["provider"] == "Cloudflare"
    assert all(message["role"] != "assistant" or message.get("content") != "done"
               for message in requests[1]["messages"])


def test_missing_input_uses_ordinary_budget_without_resetting_provider_budget(http_model, tmp_path):
    from evaluator.agentflow import AgentFlow
    from evaluator.contracts import AgentRequest
    from tests.executor.runtime_helpers import control, create_workspace, node

    _, package = create_workspace(tmp_path, entries=["check"], nodes={
        "check": node("process", node_control=control(missing="retry", max_attempts=3)),
    })
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 3:
            return httpx.Response(200, json=completion(finish="tool_calls", tools=[{
                "id": "result", "type": "function", "function": {
                    "name": "Submit_Result_check", "arguments": json.dumps({
                        "summary": "Missing evidence.", "reason_codes": ["missing_input"],
                    }),
                },
            }]))
        return httpx.Response(200, json=completion(finish="error"))

    agent = AgentFlow(package, model=http_model(handler), profile_key="openrouter",
                      workspace_store_root=tmp_path / "runs")
    report = asyncio.run(agent.run(
        AgentRequest(task_id="task", execution_id="case", text="Check the evidence."), [],
    ))
    assert report.status == "needs_review"
    assert len(requests) == 4
    entries = json.loads(Path(report.artifacts["history"]).read_text())["entries"]
    assert [entry["attempt"] for entry in entries] == [1, 2]
    assert [entry["errors"][0]["code"] for entry in entries] == ["missing_input", "provider_failure"]
    assert all(len(entry["errors"]) == 1 for entry in entries)
