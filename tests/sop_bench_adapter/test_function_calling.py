from dataclasses import dataclass
from unittest.mock import Mock

from langchain_core.messages import AIMessage

from sop_bench_adapter.function_calling import LLMFunctionCallingSOPBenchAgent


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
                    "name": "lookup",
                    "description": "Look up a record.",
                    "inputSchema": {
                        "json": {
                            "type": "object",
                            "properties": {"account_id": {"type": "string"}},
                            "required": ["account_id"],
                        }
                    },
                }
            }
        ]

    def execute_tool(self, name: str, parameters: dict) -> Call:
        return Call(name, parameters, {"status": "clear"})


def test_native_tool_call_is_executed_before_final_answer() -> None:
    bound_model = Mock()
    bound_model.invoke.side_effect = [
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "lookup",
                    "args": {"account_id": "ACC1"},
                    "id": "call-1",
                    "type": "tool_call",
                }
            ],
        ),
        AIMessage(content="<final_decision>No Action</final_decision>"),
    ]
    model = Mock()
    model.bind_tools.return_value = bound_model

    result = LLMFunctionCallingSOPBenchAgent(
        model,
        model_id="test-model",
    ).execute("RAW SOP", {"account_id": "ACC1"}, Manager())

    assert result.success is True
    assert result.output == "<final_decision>No Action</final_decision>"
    assert [call["tool"] for call in result.tool_calls] == ["lookup"]
    assert bound_model.invoke.call_count == 2
