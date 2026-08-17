from dataclasses import dataclass

from langchain_core.language_models.fake_chat_models import FakeListChatModel

from sop_bench_adapter.react import LLMReActSOPBenchAgent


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
                }
            }
        ]

    def execute_tool(self, name: str, parameters: dict) -> Call:
        return Call(name, parameters, {"status": "clear"})


def test_react_executes_action_then_returns_final_answer() -> None:
    model = FakeListChatModel(
        responses=[
            'Thought: inspect\nAction: lookup\nAction Input: {"id": "42"}',
            (
                "Thought: done\nFinal Answer: "
                "<final_decision>clear</final_decision>"
            ),
        ]
    )

    result = LLMReActSOPBenchAgent(
        model,
        model_id="test-model",
    ).execute("RAW SOP", {"id": "42"}, Manager())

    assert result.success is True
    assert result.output == "<final_decision>clear</final_decision>"
    assert result.tool_calls == [
        {
            "tool": "lookup",
            "parameters": {"id": "42"},
            "result": {"status": "clear"},
            "success": True,
            "error": None,
        }
    ]
