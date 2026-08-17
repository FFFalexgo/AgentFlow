"""Native tool-calling agent for SOP-Bench evaluations."""

import json
import time
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from sop_bench_adapter.agent import SOPBenchAgentResult, _wrap_tools
from sop_bench_adapter.baseline import _benchmark_prompt, _last_ai_text
from sop_bench_adapter.metrics import track_benchmark_task


class LLMFunctionCallingSOPBenchAgent:
    """Run the benchmark prompt with natively bound structured tools."""

    def __init__(self, model: BaseChatModel, *, model_id: str) -> None:
        self.model = model
        self.model_id = model_id

    @track_benchmark_task
    def execute(
        self,
        sop: str,
        task: dict[str, Any],
        tools: Any,
    ) -> SOPBenchAgentResult:
        """Execute one task with at most ten native tool-calling turns."""

        started_at = time.perf_counter()
        calls: list[dict[str, Any]] = []
        benchmark_tools = _wrap_tools(tools, calls)
        tools_by_name = {tool.name: tool for tool in benchmark_tools}
        model_with_tools = self.model.bind_tools(benchmark_tools)
        messages: list[Any] = [
            HumanMessage(content=_benchmark_prompt(sop, task))
        ]

        try:
            for _ in range(10):
                response = model_with_tools.invoke(messages)
                messages.append(response)
                if not response.tool_calls:
                    output = _last_ai_text(messages)
                    return SOPBenchAgentResult(
                        output=output,
                        tool_calls=calls,
                        execution_time=time.perf_counter() - started_at,
                        success=bool(output),
                        error=None if output else "LLM returned no final text",
                    )

                for tool_call in response.tool_calls:
                    name = tool_call["name"]
                    tool = tools_by_name.get(name)
                    if tool is None:
                        raise ValueError(f"Unknown benchmark tool: {name}")
                    result = tool.invoke(tool_call["args"])
                    messages.append(
                        ToolMessage(
                            content=json.dumps(result, default=str),
                            tool_call_id=tool_call["id"],
                        )
                    )

            return SOPBenchAgentResult(
                output="",
                tool_calls=calls,
                execution_time=time.perf_counter() - started_at,
                success=False,
                error="Function-calling agent stopped after 10 turns",
            )
        except Exception as error:
            return SOPBenchAgentResult(
                output="",
                tool_calls=calls,
                execution_time=time.perf_counter() - started_at,
                success=False,
                error=f"{type(error).__name__}: {error}",
            )
