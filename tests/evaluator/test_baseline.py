"""Offline verification of the provider-independent DeepAgent baseline."""

import asyncio
import base64

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage
from pydantic import PrivateAttr

from evaluator import Agent, AgentRequest, BaselineDeepAgent, EvaluatorTool, RequestDocumentSpec


class ScriptedModel(FakeMessagesListChatModel):
    _system_prompts: list[str] = PrivateAttr(default_factory=list)
    _tool_names: set[str] = PrivateAttr(default_factory=set)
    _inputs: list = PrivateAttr(default_factory=list)

    def bind_tools(self, tools, **kwargs):
        self._tool_names.update(tool.name for tool in tools)
        return self

    def _generate(self, messages, **kwargs):
        self._system_prompts.append(messages[0].text)
        self._inputs.append(messages[1].content)
        return super()._generate(messages, **kwargs)


@pytest.mark.parametrize("use_tool", [False, True])
def test_baseline_uses_supplied_model_prompt_and_isolated_cases(use_tool, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []

    def lookup(reference: str) -> str:
        calls.append(reference)
        return "Approved"

    responses = [AIMessage(content="Request approved.")]
    if use_tool:
        responses.insert(0, AIMessage(content="", tool_calls=[{
            "name": "lookup", "args": {"reference": "case"},
            "id": "lookup-call", "type": "tool_call",
        }]))
    baseline = BaselineDeepAgent(
        ScriptedModel(responses=responses),
        system_prompt="Use the supplied review policy.",
        max_steps=200,
    )
    tools = [EvaluatorTool(name="lookup", description="Look up a case.", func=lookup)] if use_tool else []

    async def execute():
        return [
            await baseline.run(AgentRequest(task_id="task", execution_id=f"case:{i}", text=f"Review {i}."), tools)
            for i in range(2)
        ]

    reports = asyncio.run(execute())
    assert list(tmp_path.iterdir()) == []
    assert isinstance(baseline, Agent)
    assert len(baseline.model._system_prompts) == (4 if use_tool else 2)
    assert all("Use the supplied review policy." in prompt for prompt in baseline.model._system_prompts)
    assert {"write_todos", "read_file", "write_file"} <= baseline.model._tool_names
    assert calls == (["case", "case"] if use_tool else [])
    for i, report in enumerate(reports):
        assert report.execution_id == f"case:{i}"
        assert report.status == "completed"
        assert report.output == "Request approved."
        assert report.artifacts == {}
        messages = report.history
        assert messages[0]["data"]["content"] == f"Review {i}."
        assert sum(message["type"] == "human" for message in messages) == 1
        assert sum(message["type"] == "tool" for message in messages) == int(use_tool)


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
    assert "GraphRecursionError" in report.diagnostics["error"]
    assert report.output == ""
    assert report.history[0]["data"]["content"] == "Check."
    assert any(message["type"] == "ai" and message["data"]["tool_calls"] for message in report.history)
    assert len(model._system_prompts) <= 2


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
        "error": f"RuntimeError: {'tool' if failure == 'tool' else 'model'} unavailable",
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
    replies = ["My order is 42.", "Yes, please cancel it."]
    questions = ["What is your order number?", "Should I cancel order 42?"]
    calls = []

    def ask_customer(message: str) -> str:
        calls.append(message)
        return replies[len(calls) - 1]

    class ConversationModel(ScriptedModel):
        def _generate(self, messages, **kwargs):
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
    report = asyncio.run(baseline.run(AgentRequest(task_id="task", execution_id="conversation", text="Cancel my order."), [tool]))

    assert calls == questions
    assert len(model._system_prompts) == 3
    assert [message["type"] for message in report.history] == ["human", "ai", "tool", "ai", "tool", "ai"]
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
        assert blocks in model._inputs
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
    assert model._inputs == [blocks]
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
    assert model._system_prompts == []
