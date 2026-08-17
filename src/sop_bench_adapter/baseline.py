"""Minimal Deep Agent control for SOP-Bench evaluations."""

import json
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from deepagents import create_deep_agent
from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelRequest,
    ModelResponse,
)
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from sop_bench_adapter.agent import (
    BENCHMARK_INTERFACE_CONTRACT,
    SOPBenchAgentResult,
    _wrap_tools,
)
from sop_bench_adapter.metrics import track_benchmark_task

BASELINE_TASK_LOCATION = """## Task location

For this solution, the structured task data is the JSON object in the user
message.
"""


class _BenchmarkToolsOnly(AgentMiddleware[Any, Any, Any]):
    """Hide every tool that was not supplied by the benchmark."""

    def __init__(self, allowed: set[str]) -> None:
        self.allowed = allowed

    def wrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[[ModelRequest[Any]], ModelResponse[Any]],
    ) -> ModelResponse[Any]:
        return handler(request.override(tools=self._allowed(request.tools)))

    async def awrap_model_call(
        self,
        request: ModelRequest[Any],
        handler: Callable[
            [ModelRequest[Any]], Awaitable[ModelResponse[Any]]
        ],
    ) -> ModelResponse[Any]:
        return await handler(
            request.override(tools=self._allowed(request.tools))
        )

    def _allowed(self, tools: list[Any]) -> list[Any]:
        return [tool for tool in tools if _tool_name(tool) in self.allowed]


class DeepAgentSOPBenchBaseline:
    """Apply the raw SOP with a Deep Agent and benchmark tools only."""

    def __init__(
        self,
        model: BaseChatModel,
        *,
        model_id: str,
        input_mode: Literal["enhanced", "benchmark"] = "enhanced",
    ) -> None:
        self.model = model
        self.model_id = model_id
        self.input_mode = input_mode

    @track_benchmark_task
    def execute(
        self,
        sop: str,
        task: dict[str, Any],
        tools: Any,
    ) -> SOPBenchAgentResult:
        """Execute one task without graph, memory, skills, or extra tools."""

        started_at = time.perf_counter()
        calls: list[dict[str, Any]] = []
        benchmark_tools = _wrap_tools(tools, calls)
        allowed_names = {tool.name for tool in benchmark_tools}
        try:
            system_prompt = _system_prompt(sop)
            user_prompt = json.dumps(task, ensure_ascii=False, sort_keys=True)
            if self.input_mode == "benchmark":
                system_prompt = ""
                user_prompt = _benchmark_prompt(sop, task)
            agent = create_deep_agent(
                model=self.model,
                tools=benchmark_tools,
                system_prompt=system_prompt,
                middleware=[_BenchmarkToolsOnly(allowed_names)],
                subagents=[],
                memory=None,
                skills=None,
            )
            result = agent.invoke(
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": user_prompt,
                        }
                    ]
                }
            )
            output = _last_ai_text(result.get("messages", []))
            return SOPBenchAgentResult(
                output=output,
                tool_calls=calls,
                execution_time=time.perf_counter() - started_at,
                success=bool(output),
                error=None if output else "Deep Agent returned no final text",
            )
        except Exception as error:
            return SOPBenchAgentResult(
                output="",
                tool_calls=calls,
                execution_time=time.perf_counter() - started_at,
                success=False,
                error=f"{type(error).__name__}: {error}",
            )

    def close(self) -> None:
        """Close the provider model when it owns external resources."""

        close = getattr(self.model, "close", None)
        if callable(close):
            close()


def _tool_name(tool: Any) -> str | None:
    if isinstance(tool, dict):
        value = tool.get("name")
    else:
        value = getattr(tool, "name", None)
    return value if isinstance(value, str) else None


def _system_prompt(sop: str) -> str:
    return (
        f"{sop.rstrip()}\n\n{BENCHMARK_INTERFACE_CONTRACT.rstrip()}\n\n"
        f"{BASELINE_TASK_LOCATION}"
    )


def _benchmark_prompt(sop: str, task: dict[str, Any]) -> str:
    """Match SOP-Bench's function-calling agent input format."""

    task_input = "\n".join(f"{key}: {value}" for key, value in task.items())
    return f"""Please follow this Standard Operating Procedure to process the given task:

<sop>
{sop}
</sop>

Task to process:
{task_input}

Follow the SOP step by step. Use the available tools to gather information and make decisions.

IMPORTANT: Once you have completed all steps, provide your final decision in the following XML format:

<final_decision>your_decision_value</final_decision>

Where your_decision_value should be the final decision as specified in the SOP. 
Provide ONLY the decision value inside the tags, without any additional explanation or formatting."""


def _last_ai_text(messages: list[Any]) -> str:
    for message in reversed(messages):
        if not isinstance(message, AIMessage):
            continue
        text = message.text
        if text:
            return text.strip()
        if isinstance(message.content, str):
            return message.content.strip()
    return ""
