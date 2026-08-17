"""Minimal text ReAct agent using SOP-Bench's original prompt."""

import json
import re
import time
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage

from sop_bench_adapter.agent import SOPBenchAgentResult
from sop_bench_adapter.metrics import track_benchmark_task

_ACTION = re.compile(
    r"Action\s*\d*\s*:\s*(.*?)\s*\nAction\s*\d*\s*Input\s*\d*\s*:\s*(.*)",
    re.DOTALL,
)
_FINAL_ANSWER = re.compile(r"Final Answer:\s*(.*)", re.DOTALL)
_FINAL_DECISION = re.compile(
    r"<final_decision>\s*(.*?)\s*</final_decision>",
    re.DOTALL,
)

REACT_PROMPT = """You are a helpful assistant that follows Standard Operating Procedures (SOPs) to solve problems.

You will be given an SOP and a task to complete. Follow the SOP step by step using the available tools.

<sop>
{sop}
</sop>

Available tools:
{tools}

Use the following format:

Question: the input question you must answer using the SOP
Thought: think about what you need to do next
Action: the action to take, should be one of [{tool_names}]
Action Input: the input to the action as a valid JSON object
Observation: the result of the action
... (this Thought/Action/Action Input/Observation can repeat N times)
Thought: I now know the final answer
Final Answer: Provide your final decision in the following XML format:

<final_decision>your_decision_value</final_decision>

Where your_decision_value should be the final decision as specified in the SOP. Provide ONLY the decision value inside the tags, without any additional explanation or formatting.

Begin!

Question: {input}
{agent_scratchpad}"""


class LLMReActSOPBenchAgent:
    """Run SOP-Bench tasks with an ordinary text-based ReAct loop."""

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
        """Execute one task using the benchmark's original ReAct prompt."""

        started_at = time.perf_counter()
        calls: list[dict[str, Any]] = []
        specs = [item.get("toolSpec", item) for item in tools.get_tool_specs()]
        descriptions = "\n".join(
            f"- {spec['name']}: {spec.get('description', spec['name'])}"
            for spec in specs
        )
        names = [spec["name"] for spec in specs]
        task_input = "\n".join(f"{key}: {value}" for key, value in task.items())
        scratchpad = ""

        try:
            for _ in range(15):
                prompt = REACT_PROMPT.format(
                    sop=sop,
                    tools=descriptions,
                    tool_names=", ".join(names),
                    input=f"Process this task according to the SOP:\n\n{task_input}",
                    agent_scratchpad=scratchpad,
                )
                response = self.model.invoke(prompt, stop=["\nObservation:"])
                text = _message_text(response)
                final = _final_output(text)
                action = _parse_action(text)
                if final is not None and action is None:
                    return SOPBenchAgentResult(
                        output=final,
                        tool_calls=calls,
                        reasoning_trace=f"{scratchpad}{text}",
                        execution_time=time.perf_counter() - started_at,
                    )
                if action is None:
                    observation = (
                        "Invalid Format: provide either Action and Action Input "
                        "or a Final Answer."
                    )
                else:
                    name, raw_input = action
                    observation = _run_tool(tools, names, name, raw_input, calls)
                scratchpad += f"{text}\nObservation: {observation}\nThought: "

            return SOPBenchAgentResult(
                output="",
                tool_calls=calls,
                reasoning_trace=scratchpad,
                execution_time=time.perf_counter() - started_at,
                success=False,
                error="ReAct stopped after 15 iterations",
            )
        except Exception as error:
            return SOPBenchAgentResult(
                output="",
                tool_calls=calls,
                reasoning_trace=scratchpad,
                execution_time=time.perf_counter() - started_at,
                success=False,
                error=f"{type(error).__name__}: {error}",
            )


def _message_text(message: AIMessage) -> str:
    if message.text:
        return message.text.strip()
    return message.content.strip() if isinstance(message.content, str) else ""


def _final_output(text: str) -> str | None:
    match = _FINAL_ANSWER.search(text)
    if match:
        return match.group(1).strip()
    match = _FINAL_DECISION.search(text)
    if match and "Action:" not in text:
        return match.group(1).strip()
    return None


def _parse_action(text: str) -> tuple[str, str] | None:
    match = _ACTION.search(text)
    if not match:
        return None
    return match.group(1).strip(), match.group(2).strip().strip('"')


def _run_tool(
    manager: Any,
    allowed_names: list[str],
    name: str,
    raw_input: str,
    calls: list[dict[str, Any]],
) -> str:
    if name not in allowed_names:
        return f"Error: {name} is not a valid tool"
    try:
        parameters = json.loads(raw_input)
        if not isinstance(parameters, dict):
            raise ValueError("Action Input must be a JSON object")
        result = manager.execute_tool(name, parameters)
        calls.append(
            {
                "tool": name,
                "parameters": parameters,
                "result": result.result,
                "success": result.success,
                "error": result.error,
            }
        )
        if not result.success:
            return f"Error: {result.error}"
        return json.dumps(result.result)
    except (json.JSONDecodeError, ValueError) as error:
        return f"Error: {error}"
