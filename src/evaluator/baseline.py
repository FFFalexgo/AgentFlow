"""Provider-independent DeepAgent baseline for the shared evaluator."""

import base64
from collections.abc import Sequence

from deepagents import create_deep_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, convert_to_messages, messages_to_dict
from langchain_core.messages.content import ContentBlock

from evaluator.contracts import Agent, AgentReport, AgentRequest, Tool
from evaluator.tools import build_base_tools


class BaselineDeepAgent(Agent):
    """Run a supplied chat model through DeepAgent with case-scoped tools.

    The caller owns model configuration and cleanup. Each run starts a fresh
    conversation and returns its history for the benchmark runner to persist.
    Cases may supply text, documents, and optional interaction tools.
    Streaming retains emitted history if the model/tool loop fails.
    """

    def __init__(
        self,
        model: BaseChatModel,
        *,
        system_prompt: str,
        max_steps: int,
    ) -> None:
        """Configure one continuous run with the complete initial dialogue."""
        if max_steps < 1:
            raise ValueError("max_steps must be at least 1.")
        self.model = model
        self.system_prompt = system_prompt
        self.max_steps = max_steps

    async def run(
        self, request: AgentRequest, tools: Sequence[Tool],
    ) -> AgentReport:
        messages = convert_to_messages(request.messages())
        if request.documents:
            blocks: list[ContentBlock] = []
            if request.text:
                blocks.append({"type": "text", "text": request.text})
            for document in request.documents:
                media_type = document.media_type.strip().lower()
                blocks.append({"type": "text", "text": f"Attachment: {document.name} ({media_type})"})
                if media_type.startswith("text/") or media_type in {
                    "application/json", "application/xml", "application/yaml",
                } or media_type.endswith(("+json", "+xml")):
                    blocks.append({"type": "text", "text": document.read_bytes().decode("utf-8")})
                else:
                    blocks.append({
                        "type": "image" if media_type.startswith("image/") else "file",
                        "mime_type": media_type,
                        "base64": base64.b64encode(document.read_bytes()).decode("ascii"),
                        "extras": {"filename": document.name},
                    })
            message = HumanMessage(content_blocks=blocks)
            if request.text:
                messages[0] = message
            else:
                messages.insert(0, message)
        agent = create_deep_agent(
            model=self.model,
            tools=build_base_tools(tools),
            system_prompt=self.system_prompt,
            subagents=[],
        )
        messages = messages or [HumanMessage(content="")]
        try:
            for state in agent.stream(
                {"messages": messages},
                config={"recursion_limit": self.max_steps},
                stream_mode="values",
            ):
                messages = state["messages"]
        except Exception as error:
            return AgentReport(
                execution_id=request.execution_id,
                status="failed",
                history=tuple(messages_to_dict(messages)),
                diagnostics={"phase": "agent", "exception_type": type(error).__name__},
            )
        return AgentReport(
            execution_id=request.execution_id,
            status="completed",
            output=messages[-1].text,
            history=tuple(messages_to_dict(messages)),
        )
