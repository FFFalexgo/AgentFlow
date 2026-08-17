from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import Mock, patch

from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import AIMessage

from sop_bench_adapter.baseline import (
    BASELINE_TASK_LOCATION,
    DeepAgentSOPBenchBaseline,
    _BenchmarkToolsOnly,
)
from sop_bench_adapter.agent import BENCHMARK_INTERFACE_CONTRACT


@dataclass
class Call:
    tool_name: str
    parameters: dict
    result: dict
    success: bool = True
    error: str | None = None


class Manager:
    def get_tool_specs(self) -> list[dict]:
        return [
            {
                "toolSpec": {
                    "name": "lookup_database",
                    "description": "Look up one record.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {"record_id": {"type": "string"}},
                            "required": ["record_id"],
                        }
                    },
                }
            }
        ]

    def execute_tool(self, name: str, parameters: dict) -> Call:
        return Call(name, parameters, {"status": "clear"})


def test_baseline_passes_policy_contract_and_no_memory_or_skills() -> None:
    compiled = Mock()
    compiled.invoke.return_value = {
        "messages": [AIMessage(content="<final_decision>clear</final_decision>")]
    }
    model = FakeListChatModel(responses=["unused"])

    with patch(
        "sop_bench_adapter.baseline.create_deep_agent",
        return_value=compiled,
    ) as create:
        result = DeepAgentSOPBenchBaseline(
            model,
            model_id="test-model",
        ).execute("RAW POLICY", {"record_id": "42"}, Manager())

    assert result.success is True
    assert result.output == "<final_decision>clear</final_decision>"
    arguments = create.call_args.kwargs
    system_prompt = arguments["system_prompt"]
    assert system_prompt.startswith("RAW POLICY\n\n")
    assert system_prompt.count(BENCHMARK_INTERFACE_CONTRACT.strip()) == 1
    assert system_prompt.count(BASELINE_TASK_LOCATION.strip()) == 1
    assert "files/task.json" not in system_prompt
    assert "JSON object in the user\nmessage" in system_prompt
    assert [tool.name for tool in arguments["tools"]] == ["lookup_database"]
    assert arguments["memory"] is None
    assert arguments["skills"] is None
    assert arguments["subagents"] == []
    assert compiled.invoke.call_args.args[0] == {
        "messages": [{"role": "user", "content": '{"record_id": "42"}'}]
    }


def test_tool_filter_keeps_only_benchmark_tools() -> None:
    middleware = _BenchmarkToolsOnly({"lookup_database"})
    request = Mock()
    request.tools = [
        SimpleNamespace(name="lookup_database"),
        SimpleNamespace(name="read_file"),
        {"name": "write_todos"},
        {"name": "task"},
    ]

    allowed = middleware._allowed(request.tools)

    assert [
        tool["name"] if isinstance(tool, dict) else tool.name
        for tool in allowed
    ] == ["lookup_database"]


def test_benchmark_input_mode_matches_native_function_calling_prompt() -> None:
    compiled = Mock()
    compiled.invoke.return_value = {
        "messages": [AIMessage(content="<final_decision>clear</final_decision>")]
    }

    with patch(
        "sop_bench_adapter.baseline.create_deep_agent",
        return_value=compiled,
    ) as create:
        DeepAgentSOPBenchBaseline(
            FakeListChatModel(responses=["unused"]),
            model_id="test-model",
            input_mode="benchmark",
        ).execute("RAW POLICY", {"record_id": "42"}, Manager())

    assert create.call_args.kwargs["system_prompt"] == ""
    prompt = compiled.invoke.call_args.args[0]["messages"][0]["content"]
    assert "<sop>\nRAW POLICY\n</sop>" in prompt
    assert "Task to process:\nrecord_id: 42" in prompt
    assert BENCHMARK_INTERFACE_CONTRACT.strip() not in prompt
    assert "<final_decision>your_decision_value</final_decision>" in prompt
