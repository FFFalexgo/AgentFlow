"""Offline verification of the provider-independent DeepAgent baseline."""

import asyncio
import base64

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from evaluator import Agent, AgentRequest, BaselineDeepAgent, ConversationMessage, ConversationTurn, EvaluatorTool, RequestDocumentSpec
from tests.evaluator.model_helpers import ScriptedModel


def test_baseline_uses_supplied_model_prompt_and_isolated_cases(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    baseline = BaselineDeepAgent(
        ScriptedModel(responses=[AIMessage(content="Request approved.")]),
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
    assert len(baseline.model._contexts) == 2
    assert all("Use the supplied review policy." in context[0].text for context in baseline.model._contexts)
    assert {"read_file", "write_file"} <= baseline.model._tool_names
    for i, report in enumerate(reports):
        assert report.execution_id == f"case:{i}"
        assert report.status == "completed"
        assert report.output == "Request approved."
        assert report.artifacts == {}
        assert report.history[0]["data"]["content"] == f"Review {i}."
        assert [message["type"] for message in report.history] == ["human", "ai"]


def test_baseline_enforces_configured_step_budget():
    def lookup() -> str:
        return "Keep checking."

    model = ScriptedModel(responses=[AIMessage(content="", tool_calls=[{
        "name": "lookup", "args": {}, "id": "lookup-call", "type": "tool_call",
    }])])
    baseline = BaselineDeepAgent(model, system_prompt="Check repeatedly.", max_steps=2)
    tool = EvaluatorTool(name="lookup", description="Check again.", func=lookup)
    report = asyncio.run(baseline.run(AgentRequest(task_id="task", execution_id="bounded", text="Check."), [tool]))
    assert report.status == "failed"
    assert report.diagnostics["exception_type"] == "GraphRecursionError"
    assert report.output == ""
    assert report.history[0]["data"]["content"] == "Check."
    assert any(message["type"] == "ai" and message["data"]["tool_calls"] for message in report.history)
    assert len(model._contexts) <= 2


@pytest.mark.parametrize("failure", ["initial_model", "later_model", "tool"])
def test_baseline_retains_emitted_history_on_execution_failure(failure):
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
    baseline = BaselineDeepAgent(model, system_prompt="Look up both records.", max_steps=200)
    tool = EvaluatorTool(name="lookup", description="Look up a record.", func=lookup)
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


def test_one_run_supports_multiple_customer_exchanges_with_history():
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
    baseline = BaselineDeepAgent(model, system_prompt="Assist the customer.", max_steps=200)
    tool = EvaluatorTool(name="ask_customer", description="Contact the customer.", func=ask_customer)
    report = asyncio.run(baseline.run(AgentRequest(task_id="task", execution_id="conversation", text="Assist with the request.", conversation=lambda: dialogue), [tool]))

    assert calls == questions
    assert len(model._contexts) == 3
    assert [message["type"] for message in report.history] == ["human", "human", "ai", "human", "ai", "tool", "ai", "tool", "ai"]
    assert report.output == "Cancellation confirmed."


@pytest.mark.parametrize("text", ["Review the attachment.", ""])
def test_baseline_supplies_documents_with_case_tools_and_isolates_cases(text):
    responses = [
        AIMessage(content="", tool_calls=[{
            "name": "lookup", "args": {}, "id": "lookup",
        }]),
        AIMessage(content="Reviewed."),
    ]
    model = ScriptedModel(responses=responses)
    baseline = BaselineDeepAgent(model, system_prompt="Review supplied evidence.", max_steps=200)
    case_tool = EvaluatorTool(name="lookup", description="Look up a case.", func=lambda: "Eligible")

    async def execute():
        return [
            await baseline.run(
                AgentRequest(task_id="task", execution_id=str(index), text=text, documents=(
                    RequestDocumentSpec(name="policy.txt", media_type="text/plain", content=content),
                )),
                [case_tool],
            )
            for index, content in enumerate([b"First policy", b"Second policy"])
        ]

    first, second = asyncio.run(execute())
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
def test_baseline_preserves_binary_document_content_blocks(name, media_type, block_type):
    content = b"binary fixture\x00\xff"
    model = ScriptedModel(responses=[AIMessage(content="Received.")])
    baseline = BaselineDeepAgent(model, system_prompt="Inspect the attachment.", max_steps=200)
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


def test_baseline_rejects_invalid_utf8_text():
    model = ScriptedModel(responses=[AIMessage(content="Unused.")])
    baseline = BaselineDeepAgent(model, system_prompt="Review.", max_steps=200)
    document = RequestDocumentSpec(name="policy.txt", media_type="text/plain", content=b"\xff")
    with pytest.raises(UnicodeDecodeError):
        asyncio.run(baseline.run(AgentRequest(task_id="task", execution_id="invalid", documents=(document,)), []))
    assert model._contexts == []


@pytest.mark.parametrize("response,response_kind", [
    (AIMessage(content=""), "empty"),
    (AIMessage(content="", additional_kwargs={"reasoning_content": "Thinking."}), "reasoning_only"),
    (AIMessage(content="I will check.", tool_calls=[dict(name="lookup", args={}, id="mixed")]), "mixed_speech_and_tool_call"),
    (AIMessage(content="", invalid_tool_calls=[dict(name="lookup", args="{", id="invalid", error="Invalid JSON")]), "malformed_tool_call"),
])
def test_automatic_dialogue_rejects_invalid_turns_before_dispatch(response, response_kind):
    calls = []

    def customer_turn(message):
        if message is not None:
            calls.append(message)
        return ConversationTurn(reply="Continue")

    model = ScriptedModel(responses=[response])
    baseline = BaselineDeepAgent(model, system_prompt="Native policy only.", max_steps=40)
    tools = [EvaluatorTool(name="lookup", description="Look up a record.", func=lambda: calls.append("lookup"))]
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
def test_empty_reply_after_write_retains_diagnostics_without_repeating_tool(reasoning):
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
    report = asyncio.run(BaselineDeepAgent(model, system_prompt="Assist.", max_steps=40).run(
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


def test_automatic_dialogue_keeps_one_cumulative_recursion_budget():
    delivered = []

    def customer_turn(message):
        if message is not None:
            delivered.append(message)
        return ConversationTurn(reply="Continue.")

    model = ScriptedModel(responses=[AIMessage(content="Still helping.") for _ in range(6)])
    baseline = BaselineDeepAgent(model, system_prompt="Assist.", max_steps=6)
    report = asyncio.run(baseline.run(AgentRequest(
        task_id="task", execution_id="bounded-dialogue", customer_turn=customer_turn,
        conversation=lambda: [ConversationMessage(role="user", content="Help please.")],
    ), []))

    assert report.status == "max_steps"
    assert report.diagnostics["exception_type"] == "GraphRecursionError"
    assert 1 <= len(delivered) <= len(model._contexts) <= 6
    assert sum(message["type"] == "human" for message in report.history) == len(delivered) + 1
