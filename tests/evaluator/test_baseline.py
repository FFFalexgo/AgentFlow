"""Offline verification of the provider-independent DeepAgent baseline."""

import asyncio
import base64
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from evaluator import Agent, AgentRequest, BaselineDeepAgent, ConversationMessage, ConversationTurn, EvaluatorTool, RequestDocumentSpec
from provider import ModelHandle, ModelMetadata, ModelProvider, ModelSelection, ProviderSession
from tests.evaluator.model_helpers import ScriptedModel
from tests.session_helpers import model_session


def test_baseline_records_identity_usage_and_resource_ownership(tmp_path, monkeypatch):
    model = ScriptedModel(responses=[
        AIMessage(content="", tool_calls=[{"name": "noop", "args": {}, "id": "domain-call"}]),
        AIMessage("Done."),
    ])
    model.responses = [
        response.model_copy(update={"response_metadata": {
            "model_usage": {"input_tokens": 2, "output_tokens": 3},
        }}) for response in model.responses
    ]

    def build(session, alias, spec):
        session._stack.callback(model.close)
        return ModelHandle(model, ModelMetadata(alias=alias, model_id=spec.model_id, provider=spec.provider, parameters=spec.parameters, region=None))

    config = tmp_path / "models.toml"
    config.write_text("""
[models.default]
provider = "bedrock"
[models.default.aliases.a]
[models.configured-model]
provider = "bedrock"
temperature = 0
[models.configured-model.aliases.a]

[role_defaults.agent]
model = "default"
alias = "a"
""", encoding="utf-8")
    monkeypatch.setattr(ProviderSession, "_build", build)
    with ModelProvider(config, default_overrides={"agent": ModelSelection("configured-model", "a")}).open() as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Complete.", max_steps=10)
        report = asyncio.run(baseline.run(
            AgentRequest(task_id="task", execution_id="run", text="Complete."),
            [EvaluatorTool(name="noop", description="Do nothing.", func=lambda: "domain fact")],
        ))
        assert report.status == "completed", report.diagnostics
        assert report.agent_record.model_id == "configured-model"
        assert report.usage["input_tokens"] == 4 and report.usage["output_tokens"] == 6
        assert len(model._contexts) == 2
        assert "domain-call" in str(model._contexts[1])
        assert "domain fact" in str(model._contexts[1])
        assert model._closed == 0
    assert model._closed == 1


def test_failed_default_resolution_reports_no_attribution(tmp_path):
    config = tmp_path / "models.toml"
    config.write_text("""
[models.configured]
provider = "bedrock"
""", encoding="utf-8")
    with ModelProvider(config).open() as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Complete.", max_steps=10)
        report = asyncio.run(baseline.run(
            AgentRequest(task_id="case", execution_id="run", text="Complete."), [],
        ))
    assert report.status == "failed"
    assert report.diagnostics["exception_type"] == "ProviderConfigurationError"
    assert report.agent_record is None and report.usage is None


def test_concurrent_runs_in_one_session_keep_separate_model_histories(tmp_path, monkeypatch):
    barrier = Barrier(2, timeout=5)
    models = []
    config = tmp_path / "models.toml"
    config.write_text("""
[models.configured]
provider = "bedrock"
[models.configured.aliases.a]

[role_defaults.agent]
model = "configured"
alias = "a"
""", encoding="utf-8")

    class ConcurrentModel(ScriptedModel):
        def _generate(self, *args, **kwargs):
            barrier.wait()
            return super()._generate(*args, **kwargs)

    def build(session, alias, spec):
        model = ConcurrentModel(responses=[
            AIMessage(content="", tool_calls=[{"name": "noop", "args": {}, "id": "domain-call"}]),
            AIMessage("Done."),
        ])
        models.append(model)
        session._stack.callback(model.close)
        return ModelHandle(model, ModelMetadata(alias=alias, model_id=spec.model_id, provider=spec.provider, parameters={}, region=None))

    monkeypatch.setattr(ProviderSession, "_build", build)
    with ModelProvider(config).open() as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Complete.", max_steps=10)

        def run(identity):
            return asyncio.run(baseline.run(
                AgentRequest(task_id=identity, execution_id=identity, text=identity),
                [EvaluatorTool(name="noop", description="Do nothing.", func=lambda: "fact")],
            ))

        with ThreadPoolExecutor(max_workers=2) as pool:
            reports = list(pool.map(run, ["first-case", "second-case"]))
        assert all(report.status == "completed" for report in reports)
        assert all(report.agent_record.model_id == "configured" for report in reports)
        assert len(models) == 2 and models[0] is not models[1]
        for model in models:
            assert len(model._contexts) == 2
            context = str(model._contexts[1])
            assert ("first-case" in context) != ("second-case" in context)


def test_framework_cancellation_propagates(monkeypatch):
    class CancelledModel(ScriptedModel):
        def _generate(self, *args, **kwargs):
            raise asyncio.CancelledError()

    with model_session(monkeypatch, CancelledModel(responses=[])) as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Complete.", max_steps=10)
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(baseline.run(
                AgentRequest(task_id="case", execution_id="run", text="Complete."), [],
            ))


def test_baseline_serializes_redacted_reasoning_bytes(monkeypatch):
    model = ScriptedModel(responses=[AIMessage(content=[
        {
            "type": "reasoning_content",
            "reasoning_content": {
                "type": "redacted_reasoning_content",
                "redacted_content": b"rsn_encrypted",
            },
        },
        {"type": "text", "text": "Complete."},
    ])])
    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(
            provider_session=session, system_prompt="Complete the request.", max_steps=200,
        )
        report = asyncio.run(baseline.run(
            AgentRequest(task_id="task", execution_id="reasoning", text="Proceed."),
            [],
        ))

    json.dumps(report.history)
    assert report.history[1]["data"]["content"][0]["reasoning_content"][
        "redacted_content"
    ] == "rsn_encrypted"


def test_baseline_uses_supplied_model_prompt_and_isolated_cases(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    model = ScriptedModel(responses=[AIMessage(content="Request approved.")])
    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(
            provider_session=session,
            system_prompt="Use the supplied review policy.",
            max_steps=200,
        )

        async def execute():
            return [
                await baseline.run(AgentRequest(task_id="task", execution_id=f"case:{i}", text=f"Review {i}."), [])
                for i in range(2)
            ]

        reports = asyncio.run(execute())
    assert list(tmp_path.iterdir()) == []
    assert isinstance(baseline, Agent)
    assert len(model._contexts) == 2
    assert all("Use the supplied review policy." in context[0].text for context in model._contexts)
    assert {"read_file", "write_file"} <= model._tool_names
    for i, report in enumerate(reports):
        assert report.execution_id == f"case:{i}"
        assert report.status == "completed"
        assert report.output == "Request approved."
        assert report.artifacts == {}
        assert report.history[0]["data"]["content"] == f"Review {i}."
        assert [message["type"] for message in report.history] == ["human", "ai"]


def test_baseline_enforces_configured_step_budget(monkeypatch):
    def lookup() -> str:
        return "Keep checking."

    model = ScriptedModel(responses=[AIMessage(content="", tool_calls=[{
        "name": "lookup", "args": {}, "id": "lookup-call", "type": "tool_call",
    }])])
    tool = EvaluatorTool(name="lookup", description="Check again.", func=lookup)
    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Check repeatedly.", max_steps=2)
        report = asyncio.run(baseline.run(AgentRequest(task_id="task", execution_id="bounded", text="Check."), [tool]))
    assert report.status == "failed"
    assert report.diagnostics["exception_type"] == "GraphRecursionError"
    assert report.output == ""
    assert report.history[0]["data"]["content"] == "Check."
    assert any(message["type"] == "ai" and message["data"]["tool_calls"] for message in report.history)
    assert len(model._contexts) <= 2


@pytest.mark.parametrize("failure", ["initial_model", "later_model", "tool"])
def test_baseline_retains_emitted_history_on_execution_failure(monkeypatch, failure):
    class FailingModel(ScriptedModel):
        def _generate(self, messages, **kwargs):
            if failure == "initial_model" or (failure == "later_model" and self.i == 1):
                raise RuntimeError("model unavailable")
            return super()._generate(messages, **kwargs)

    calls = []

    def lookup(reference: str) -> str:
        calls.append(reference)
        if reference == "second":
            raise RuntimeError("tool unavailable")
        return "First lookup completed."

    model = FailingModel(responses=[
        *[AIMessage(content="", tool_calls=[{
            "name": "lookup", "args": {"reference": reference}, "id": reference,
        }]) for reference in ["first", "second"]],
        AIMessage(content="Should not complete."),
    ])
    tool = EvaluatorTool(name="lookup", description="Look up a record.", func=lookup)
    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Look up both records.", max_steps=200)
        report = asyncio.run(baseline.run(AgentRequest(task_id="task", execution_id="failure", text="Review records."), [tool]))

    assert report.execution_id == "failure"
    assert report.status == "failed"
    assert report.output == ""
    assert report.diagnostics == {
        "phase": "agent",
        "exception_type": "RuntimeError",
    }
    types = [message["type"] for message in report.history]
    if failure == "initial_model":
        assert types == ["human"]
        assert calls == []
    else:
        assert types == (["human", "ai", "tool", "ai"] if failure == "tool" else ["human", "ai", "tool"])
        assert report.history[1]["data"]["tool_calls"][0]["args"] == {"reference": "first"}
        assert report.history[2]["data"]["tool_call_id"] == "first"
        assert report.history[2]["data"]["content"] == "First lookup completed."
        if failure == "tool":
            assert report.history[-1]["data"]["tool_calls"][0]["id"] == "second"
        assert calls == (["first", "second"] if failure == "tool" else ["first"])


def test_one_run_supports_multiple_customer_exchanges_with_history(monkeypatch):
    dialogue = (
        ConversationMessage(role="user", content="I need help with an order."),
        ConversationMessage(role="assistant", content="What would you like to do?"),
        ConversationMessage(role="user", content="Cancel it, please."),
    )
    replies = ["My order is 42.", "Yes, please cancel it."]
    questions = ["What is your order number?", "Should I cancel order 42?"]
    calls = []

    def ask_customer(message: str) -> str:
        calls.append(message)
        return replies[len(calls) - 1]

    class ConversationModel(ScriptedModel):
        def _generate(self, messages, **kwargs):
            assert [message.content for message in messages[2:5]] == [message.content for message in dialogue]
            received = [message.content for message in messages if isinstance(message, ToolMessage)]
            assert received == replies[:self.i]
            return super()._generate(messages, **kwargs)

    model = ConversationModel(responses=[
        *[AIMessage(content="", tool_calls=[{
            "name": "ask_customer", "args": {"message": question}, "id": f"ask-{index}",
        }]) for index, question in enumerate(questions)],
        AIMessage(content="Cancellation confirmed."),
    ])
    tool = EvaluatorTool(name="ask_customer", description="Contact the customer.", func=ask_customer)
    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Assist the customer.", max_steps=200)
        report = asyncio.run(baseline.run(AgentRequest(task_id="task", execution_id="conversation", text="Assist with the request.", conversation=lambda: dialogue), [tool]))

    assert calls == questions
    assert len(model._contexts) == 3
    assert [message["type"] for message in report.history] == ["human", "human", "ai", "human", "ai", "tool", "ai", "tool", "ai"]
    assert report.output == "Cancellation confirmed."


@pytest.mark.parametrize("text", ["Review the attachment.", ""])
def test_baseline_supplies_documents_with_case_tools_and_isolates_cases(monkeypatch, text):
    responses = [
        AIMessage(content="", tool_calls=[{
            "name": "lookup", "args": {}, "id": "lookup",
        }]),
        AIMessage(content="Reviewed."),
    ]
    model = ScriptedModel(responses=responses)
    case_tool = EvaluatorTool(name="lookup", description="Look up a case.", func=lambda: "Eligible")

    async def execute(baseline):
        return [
            await baseline.run(
                AgentRequest(task_id="task", execution_id=str(index), text=text, documents=(
                    RequestDocumentSpec(name="policy.txt", media_type="text/plain", content=content),
                )),
                [case_tool],
            )
            for index, content in enumerate([b"First policy", b"Second policy"])
        ]

    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Review supplied evidence.", max_steps=200)
        first, second = asyncio.run(execute(baseline))
    for report, expected, excluded in [(first, "First policy", "Second policy"), (second, "Second policy", "First policy")]:
        tool_outputs = [message["data"]["content"] for message in report.history if message["type"] == "tool"]
        assert tool_outputs == ["Eligible"]
        blocks = report.history[0]["data"]["content"]
        assert blocks in [context[1].content for context in model._contexts]
        assert any("policy.txt" in block["text"] for block in blocks)
        assert any(expected == block["text"] for block in blocks)
        assert all(excluded not in block["text"] for block in blocks)
        if text:
            assert blocks[0] == {"type": "text", "text": text}
    assert not {"list_request_documents", "read_request_document"} & model._tool_names


@pytest.mark.parametrize("name,media_type,block_type", [
    ("scan.png", "image/png", "image"),
    ("attachment.pdf", "application/pdf", "file"),
])
def test_baseline_preserves_binary_document_content_blocks(monkeypatch, name, media_type, block_type):
    content = b"binary fixture\x00\xff"
    model = ScriptedModel(responses=[AIMessage(content="Received.")])
    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Inspect the attachment.", max_steps=200)
        report = asyncio.run(baseline.run(AgentRequest(task_id="task", execution_id="binary", documents=(
            RequestDocumentSpec(name=name, media_type=media_type, content=content),
        )), []))
    blocks = report.history[0]["data"]["content"]
    assert [context[1].content for context in model._contexts] == [blocks]
    assert name in blocks[0]["text"]
    assert blocks[1]["type"] == block_type
    assert blocks[1]["mime_type"] == media_type
    assert blocks[1]["extras"]["filename"] == name
    assert base64.b64decode(blocks[1]["base64"]) == content


def test_baseline_rejects_invalid_utf8_text(monkeypatch):
    model = ScriptedModel(responses=[AIMessage(content="Unused.")])
    document = RequestDocumentSpec(name="policy.txt", media_type="text/plain", content=b"\xff")
    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Review.", max_steps=200)
        with pytest.raises(UnicodeDecodeError):
            asyncio.run(baseline.run(AgentRequest(task_id="task", execution_id="invalid", documents=(document,)), []))
    assert model._contexts == []


@pytest.mark.parametrize("response,response_kind", [
    (AIMessage(content=""), "empty"),
    (AIMessage(content="", additional_kwargs={"reasoning_content": "Thinking."}), "reasoning_only"),
    (AIMessage(content="I will check.", tool_calls=[dict(name="lookup", args={}, id="mixed")]), "mixed_speech_and_tool_call"),
    (AIMessage(content="", invalid_tool_calls=[dict(name="lookup", args="{", id="invalid", error="Invalid JSON")]), "malformed_tool_call"),
])
def test_automatic_dialogue_rejects_invalid_turns_before_dispatch(monkeypatch, response, response_kind):
    calls = []

    def customer_turn(message):
        if message is not None:
            calls.append(message)
        return ConversationTurn(reply="Continue")

    model = ScriptedModel(responses=[response])
    tools = [EvaluatorTool(name="lookup", description="Look up a record.", func=lambda: calls.append("lookup"))]
    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Native policy only.", max_steps=40)
        report = asyncio.run(baseline.run(AgentRequest(
            task_id="task", execution_id="invalid-turn", customer_turn=customer_turn,
            conversation=lambda: [ConversationMessage(role="user", content="Help please.")],
        ), tools))

    assert report.status == "failed"
    assert report.diagnostics["exception_type"] == "InvalidModelResponseError"
    assert report.diagnostics["response_kind"] == response_kind
    assert report.diagnostics["retryable"] is False
    assert calls == []
    assert model._tool_names == {"lookup"}
    assert model._tool_choices == ["auto"]
    assert model._contexts[0][0].text == "Native policy only."
    assert report.history[-1]["type"] == "ai"


@pytest.mark.parametrize("reasoning", [None, "Private reasoning must not be delivered."])
def test_empty_reply_after_write_retains_diagnostics_without_repeating_tool(monkeypatch, reasoning):
    writes, delivered = [], []

    def customer_turn(message):
        if message is not None:
            delivered.append(message)
        return ConversationTurn(reply="Continue.")

    response = AIMessage(
        content="", additional_kwargs={"reasoning_content": reasoning} if reasoning else {},
        response_metadata={
            "id": "gen-fixture", "provider": "Cloudflare", "finish_reason": "stop",
            "native_finish_reason": "stop", "cost": 0.001, "private_field": "not diagnostic",
        },
        usage_metadata={"input_tokens": 100, "output_tokens": 30, "total_tokens": 130},
    )
    model = ScriptedModel(responses=[
        AIMessage(content="", tool_calls=[dict(name="update_address", args={}, id="write")]),
        response,
    ])
    with model_session(monkeypatch, model) as session:
        report = asyncio.run(BaselineDeepAgent(provider_session=session, system_prompt="Assist.", max_steps=40).run(
            AgentRequest(task_id="task", execution_id="empty-after-write", customer_turn=customer_turn,
                         conversation=lambda: [ConversationMessage(role="user", content="Confirmed.")]),
            [EvaluatorTool(name="update_address", description="Update the address.",
                           func=lambda: writes.append("updated") or "Address updated.")],
        ))

    assert report.status == "failed"
    assert writes == ["updated"] and delivered == []
    assert len(model._contexts) == 2
    assert report.history[-2]["data"]["content"] == "Address updated."
    assert report.history[-1]["data"]["additional_kwargs"] == response.additional_kwargs
    assert report.diagnostics == {
        "phase": "agent", "exception_type": "InvalidModelResponseError",
        "error_code": "invalid_model_response",
        "response_kind": "reasoning_only" if reasoning else "empty",
        "retryable": False,
        "id": "gen-fixture", "provider": "Cloudflare", "finish_reason": "stop",
        "native_finish_reason": "stop", "cost": 0.001, "usage": response.usage_metadata,
    }


def test_automatic_dialogue_keeps_one_cumulative_recursion_budget(monkeypatch):
    delivered = []

    def customer_turn(message):
        if message is not None:
            delivered.append(message)
        return ConversationTurn(reply="Continue.")

    model = ScriptedModel(responses=[AIMessage(content="Still helping.") for _ in range(6)])
    with model_session(monkeypatch, model) as session:
        baseline = BaselineDeepAgent(provider_session=session, system_prompt="Assist.", max_steps=6)
        report = asyncio.run(baseline.run(AgentRequest(
            task_id="task", execution_id="bounded-dialogue", customer_turn=customer_turn,
            conversation=lambda: [ConversationMessage(role="user", content="Help please.")],
        ), []))

    assert report.status == "max_steps"
    assert report.diagnostics["exception_type"] == "GraphRecursionError"
    assert 1 <= len(delivered) <= len(model._contexts) <= 6
    assert sum(message["type"] == "human" for message in report.history) == len(delivered) + 1
