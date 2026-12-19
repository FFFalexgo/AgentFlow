import base64
import json
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, LLMResult

from executor.telemetry.trajectory import build_execution_summary, build_trajectory, serialize_messages, write_trajectory
from executor.validation import DEFAULT_HISTORY_SCHEMA, validate_history
from provider.telemetry import ModelUsageRecorder


def test_write_trajectory_base64_encodes_provider_bytes(tmp_path) -> None:
    redacted_content = b"\xff\x00opaque-reasoning"
    message = AIMessage(
        content=[
            {
                "type": "reasoning_content",
                "reasoning_content": {
                    "type": "redacted_reasoning",
                    "redacted_content": redacted_content,
                },
            }
        ]
    )

    relative_path = write_trajectory(
        audit_directory=tmp_path,
        owner_id="process",
        attempt=1,
        messages=[message],
    )

    written = json.loads((tmp_path / relative_path).read_text(encoding="utf-8"))
    encoded = written[0]["content"][0]["reasoning_content"]["redacted_content"]
    assert base64.b64decode(encoded) == redacted_content
    assert message.content[0]["reasoning_content"]["redacted_content"] == redacted_content


def test_trajectory_shows_reasoning_text_and_keeps_redaction_marker() -> None:
    message = AIMessage(content=[
        {"type": "reasoning_content", "reasoning_content": {"text": "Find the name.", "signature": ""}},
        {"type": "reasoning_content", "reasoning_content": {"type": "redacted_reasoning", "redacted_content": b"opaque"}},
        {"type": "text", "text": "Acme Corp"},
    ])

    trajectory = build_trajectory([message])

    assert trajectory["turns"][0]["response_message"]["content"] == [
        {"type": "text", "text": "Find the name."},
        {"type": "text", "text": "[reasoning_content]"},
        {"type": "text", "text": "Acme Corp"},
    ]


def test_trajectory_and_recorder_read_the_same_provider_usage():
    message = AIMessage(
        "done",
        response_metadata={"model_usage": {
            "input_tokens": 1_000, "output_tokens": 100, "total_tokens": 1_100,
            "cache_read_tokens": 300, "cache_write_tokens": 350, "model_latency_ms": 75,
        }},
    )
    callback = ModelUsageRecorder()
    run_id = uuid4()
    callback.on_chat_model_start({}, [[]], run_id=run_id)
    callback.on_llm_end(LLMResult(generations=[[ChatGeneration(message=message)]]), run_id=run_id)
    snapshot = callback.snapshot()
    for messages in ([message], serialize_messages([message])):
        usage = build_trajectory(messages)["turns"][0]["usage"]
        assert usage["cache_write_tokens"] == 350
        assert usage["total_tokens"] == 1_100
        assert usage["model_latency_ms"] == 75
        assert all(snapshot[key] == value for key, value in usage.items() if key != "total_tokens")


def test_trajectory_pairs_tool_requests_with_results():
    trajectory = build_trajectory([
        HumanMessage("Read the record."),
        AIMessage("", tool_calls=[{"id": "tool-1", "name": "lookup", "args": {}}]),
        ToolMessage("record found", tool_call_id="tool-1"),
        AIMessage("Done."),
    ])
    turns = trajectory["turns"]
    assert turns[0]["tool_invocations"][0]["tool_call_id"] == "tool-1"
    assert turns[0]["tool_invocations"][0]["result"] == "record found"
    assert turns[1]["request_message"]["tool_call_id"] == "tool-1"


@pytest.fixture
def history_example():
    path = DEFAULT_HISTORY_SCHEMA.with_name("node-history.example.json")
    return json.loads(path.read_text(encoding="utf-8"))


def test_existing_history_example_satisfies_current_contract(history_example):
    history = history_example
    validate_history(history, history["history_metadata"]["execution_id"])
    assert len(history["entries"]) == 5
    assert len(history["hook_entries"]) == 1
    snapshot = history["hook_entries"][0]["result"]["memory"]["append_notes"]
    assert snapshot.startswith("# Runtime Memory\n")
    assert history["history_metadata"]["execution_id"] in snapshot
    assert "## Predefined variables" in snapshot
    assert "## Agent working memory" in snapshot
    assert all(
        entry["result"] and entry["agent_record"] and entry["trajectory"]["turns"]
        for entry in [*history["entries"], *history["hook_entries"]]
    )


def test_existing_history_example_usage_and_trajectory_are_consistent(history_example):
    history = history_example
    assert history["execution_graph_summary"] == build_execution_summary(
        history["entries"], history["hook_entries"],
    )
    for entry in [*history["entries"], *history["hook_entries"]]:
        turns = entry["trajectory"]["turns"]
        assert [turn["turn_index"] for turn in turns] == list(range(len(turns)))
        for key in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "model_latency_ms"):
            assert entry["usage"][key] == sum(turn["usage"][key] for turn in turns)
        for turn in turns:
            usage = turn["usage"]
            assert usage["total_tokens"] == usage["input_tokens"] + usage["output_tokens"]
            assert all(tool["tool_call_id"] and tool["result"] is not None for tool in turn["tool_invocations"])
