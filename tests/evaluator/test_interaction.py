"""Optional interaction support works without a benchmark integration."""

import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import ToolException
from pydantic import ValidationError

from evaluator import AgentRequest, ConversationMessage, EvaluatorTool, ModelConversation, ToolCallRecord, ToolSession, TrajectoryMessage, build_base_tool
from evaluator.tools import validate_trajectory


def test_request_reads_validated_live_dialogue_without_serializing_its_source():
    dialogue = [ConversationMessage(role="assistant", content="Welcome.")]
    request = AgentRequest(execution_id="case", task_id="task", text="Policy.", conversation=lambda: tuple(dialogue))
    assert request.messages("latest") == [{"role": "user", "content": "Policy."}]
    dialogue.append(ConversationMessage(role="user", content="Please help."))
    assert request.messages("full")[1:] == [message.model_dump() for message in dialogue]
    assert request.messages("latest")[-1] == dialogue[-1].model_dump()
    assert len(dialogue) == 2
    assert "conversation" not in json.loads(request.model_dump_json())
    with pytest.raises(ValueError, match="Conversation mode"):
        request.messages("invalid")
    for invalid in [{"role": "system", "content": "Private prompt"}, {"role": "user", "content": 42}, {"role": "user", "content": "Thinking", "tool_calls": []}]:
        dialogue.append(invalid)
        with pytest.raises(ValidationError):
            request.messages("latest")
        dialogue.pop()


def test_shared_session_preserves_roles_schemas_records_and_serial_mutations():
    state = {"values": []}

    def append(value: int = 3) -> dict:
        state["values"].append(value)
        return state

    tool = EvaluatorTool("append", "Append a value.", append)
    session = ToolSession({"operator": [tool], "reviewer": []})
    bound = build_base_tool(session.wrap_tool("operator", "append"))
    first = bound.invoke({})
    assert json.loads(first) == {"values": [3]}
    with ThreadPoolExecutor(max_workers=2) as pool:
        outputs = list(pool.map(lambda value: bound.invoke({"value": value}), [4, 5]))
    assert sorted(len(json.loads(output)["values"]) for output in outputs) == [2, 3]
    assert json.loads(first) == {"values": [3]}
    call = ToolCallRecord(id="operator_1", name="append", arguments={"value": 9}, requestor="reviewer")
    message = TrajectoryMessage(role="reviewer", tool_calls=(call,))
    assert session.process_turn(message)[0].error
    call.arguments["value"] = 99
    assert session.trajectory[-2].tool_calls[0].arguments["value"] == 9
    before = len(session.trajectory)
    with pytest.raises(ValueError, match="unique"):
        session.process_turn(message)
    assert len(session.trajectory) == before
    validate_trajectory(tuple(session.trajectory))
    assert sorted(state["values"]) == [3, 4, 5]
    assert ToolSession({"operator": [tool]}).trajectory == []
    session.close()
    with pytest.raises(ValueError, match="closed"):
        bound.invoke({})


@pytest.mark.parametrize("failure", ["arguments", "business", "unexpected", "serialization"])
def test_session_error_policy_is_explicit(failure):
    writes = []

    def change(value: int) -> object:
        writes.append(value)
        if failure == "business":
            raise ToolException("Rejected after mutation")
        if failure == "unexpected":
            raise ValueError("Private implementation detail")
        return object()

    session = ToolSession({"worker": [EvaluatorTool("change", "Change state.", change)]})
    tool = session.wrap_tool("worker", "change")
    if failure in {"arguments", "business"}:
        assert tool.func(value="invalid" if failure == "arguments" else 1).startswith("Error:")
        assert session.execution_error is None
    else:
        with pytest.raises(ValueError):
            tool.func(value=1)
        assert session.execution_error is not None
        assert "Private implementation detail" not in session.trajectory[-1].content
    assert writes == ([] if failure == "arguments" else [1])
    assert session.trajectory[-1].error
    validate_trajectory(tuple(session.trajectory))


@pytest.mark.parametrize("exhausted", [False, True])
def test_conversation_uses_supplied_roles_prompt_and_single_execution_owner(exhausted):
    writes, seen = [], []
    tool = EvaluatorTool("save", "Save a value.", lambda value: writes.append(value) or "saved")
    session = ToolSession({"reviewer": [tool]})

    class Model:
        def bind_tools(self, tools):
            assert [t.name for t in tools] == ["save"]
            return self

        def invoke(self, messages):
            seen.append(messages)
            if len(seen) == 1 or exhausted:
                return AIMessage(content="Working", tool_calls=[dict(id=f"remote_{len(seen)}", name="save", args={"value": 7})])
            assert isinstance(messages[-1], ToolMessage)
            assert messages[-1].tool_call_id == "remote_1" and messages[-1].content == "saved"
            return AIMessage(content="Finished")

    conversation = ModelConversation(
        Model(), "Caller-owned instructions", process_turn=session.process_turn,
        tools=[tool], max_tool_turns=1, speaker="reviewer", partner="operator",
    )
    conversation.prefill([TrajectoryMessage(role="reviewer", content="Ready")])
    assert conversation.respond_to("Proceed") == (None if exhausted else "Finished")
    assert seen[0][0].content == "Caller-owned instructions"
    assert isinstance(seen[0][1], AIMessage) and isinstance(seen[0][2], HumanMessage)
    assert writes == [7] and len(seen) == 2
    assert conversation.limit_reached is exhausted
    assert [m.role for m in session.trajectory] == ["reviewer", "operator", "reviewer", "tool"] + ([] if exhausted else ["reviewer"])
    validate_trajectory(tuple(session.trajectory))
    if exhausted:
        before = len(session.trajectory)
        assert conversation.respond_to("Retry") is None
        assert len(session.trajectory) == before and len(seen) == 2
