"""Model-controlled graph execution for benchmark ablations."""

import asyncio
import json
from collections.abc import Callable, Sequence
from typing import Any, Literal

from deepagents import create_deep_agent
from langchain.agents.middleware.types import AgentMiddleware, AgentState, ModelCallResult, ModelRequest, hook_config
from langchain.agents.structured_output import ToolStrategy
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage, messages_to_dict
from langchain_core.tools import BaseTool
from langgraph.errors import GraphRecursionError, NodeCancelledError
from langgraph.prebuilt.tool_node import ToolCallRequest
from langgraph.runtime import Runtime
from langgraph.types import Command
from pydantic import BaseModel, ConfigDict, model_validator

from evaluator.contracts import Agent, AgentReport, AgentRequest, ConversationTurn, Tool
from evaluator.tools import build_base_tools
from executor.graph import PolicyGraph
from executor.settings import DEFAULT_MCP_CONFIG
from executor.tool.tool_cache import ToolCache
from provider import ModelHandle, ProviderSession


class LLMRouterStepResult(BaseModel):
    """One node execution and model-selected transition, local to the evaluator."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["waiting", "advance", "completed", "blocked"]
    summary: str
    assistant_message: str | None = None
    next_node_id: str | None = None

    @model_validator(mode="after")
    def validate_transition(self) -> "LLMRouterStepResult":
        """Require a customer message when waiting and a target only when advancing."""
        if self.status == "waiting" and not (self.assistant_message or "").strip():
            raise ValueError("Waiting requires a nonempty assistant_message.")
        if self.status == "advance":
            if not (self.next_node_id or "").strip():
                raise ValueError("Advance requires next_node_id.")
        elif self.next_node_id is not None:
            raise ValueError("Only advance accepts next_node_id.")
        return self


class _RoutingTools(AgentMiddleware):
    """Expose benchmark tools and stop when the native customer session ends."""

    def __init__(
        self, tools: list[BaseTool], prompt: str,
        customer_turn: Callable[[str | None], ConversationTurn] | None,
    ) -> None:
        self.tools_by_name = {tool.name: tool for tool in tools}
        self.prompt = prompt
        self.customer_turn = customer_turn

    def wrap_model_call(
        self, request: ModelRequest, handler: Callable[[ModelRequest], ModelCallResult],
    ) -> ModelCallResult:
        """Replace DeepAgent's filesystem/subagent instructions and tool exposure."""
        return handler(request.override(
            tools=list(self.tools_by_name.values()), system_message=SystemMessage(content=self.prompt),
        ))

    def wrap_tool_call(
        self, request: ToolCallRequest,
        handler: Callable[[ToolCallRequest], ToolMessage | Command[Any]],
    ) -> ToolMessage | Command[Any]:
        """Prevent hidden framework calls and calls after native customer termination."""
        call = request.tool_call
        if call["name"] not in self.tools_by_name or (
            self.customer_turn is not None and self.customer_turn(None).status != "active"
        ):
            return ToolMessage(content="Tool is unavailable.", tool_call_id=call["id"], name=call["name"], status="error")
        return handler(request)

    @hook_config(can_jump_to=["end"])
    def before_model(self, state: AgentState, runtime: Runtime) -> dict[str, Any] | None:
        """Avoid another model turn after a tool exchange ends the customer session."""
        if self.customer_turn is not None and self.customer_turn(None).status != "active":
            return {"jump_to": "end"}
        return None


class LLMRoutingAgent(Agent):
    """Run one persistent DeepAgent per case, using the original graph as guidance."""

    def __init__(
        self, graph: PolicyGraph, *,
        node_recursion_limit: int,
        provider_session: ProviderSession,
    ) -> None:
        """Read the node catalogue without editing the source graph or overlay."""
        if node_recursion_limit < 1:
            raise ValueError("node_recursion_limit must be positive.")
        self.graph = graph
        self.provider_session = provider_session
        self.node_recursion_limit = node_recursion_limit
        nodes = json.loads(graph.graph_path.read_text(encoding="utf-8"))["nodes"]
        self.node_ids = tuple(nodes)
        self.max_node_steps = 2 * len(nodes)
        catalogue = {
            node_id: {key: value[key] for key in ("title", "category", "next", "branches") if key in value}
            for node_id, value in nodes.items()
        }
        self.prompt = (
            "Execute and route one compiled policy graph. Execute only the current node's supplied policy prompt. "
            "Use the conversation and tool history in this persistent session; do not invent policy text or facts. "
            "All agent-side benchmark tools are available at every node. Use ask_customer to deliver customer messages, "
            "or return waiting with assistant_message to request one exchange and continue the same node. "
            "Never repeat a message already delivered by a tool. Any assistant_message is delivered once by the harness. "
            "After a nonterminal node, return advance and next_node_id. Select any ID in the catalogue, including "
            "the current or an earlier node. Original successors guide you; the harness does not correct your route. "
            "Return completed only after all required actions succeed, or blocked when policy requires it. "
            "Return LLMRouterStepResult; retain verified facts and node results in summary and conversation history. "
            "This loop has no executor memory files, output hooks, or separate node-result envelope. "
            "The catalogue contains routing guidance, not other nodes' policy prompts.\n\n"
            + json.dumps({"entry_nodes": graph.entry_nodes, "nodes": catalogue}, ensure_ascii=False)
        )

    async def run(self, request: AgentRequest, tools: Sequence[Tool]) -> AgentReport:
        """Execute bounded node steps, preserving history and route on success or failure."""
        if request.documents:
            raise ValueError("LLM routing currently supports text-based benchmark cases only.")
        local_references = list(dict.fromkeys(ref for node_id in self.node_ids for ref in self.graph.node_local_tools(node_id)))
        mcp_references = list(dict.fromkeys(ref for node_id in self.node_ids for ref in self.graph.node_mcp_tools(node_id)))
        # Case-owned implementations take precedence over package tools with the same name.
        tool_cache = ToolCache(self.graph.package_root, DEFAULT_MCP_CONFIG)
        all_tools = {
            tool.name: tool
            for tool in (
                *tool_cache.local_tools(local_references),
                *tool_cache.mcp_tools(mcp_references),
            )
        }
        all_tools.update({tool.name: tool for tool in build_base_tools(tools)})
        handle: ModelHandle | None = None
        messages = []
        steps = []
        seen = 0
        current = self.graph.entry_nodes[0]
        status = "max_steps"
        diagnostics = {"steps": steps, "max_node_steps": self.max_node_steps}
        try:
            handle = self.provider_session.resolve(self.provider_session.default("agent"), scope=f"{request.execution_id}/llm-routing")
            agent = create_deep_agent(
                model=handle.model, tools=list(all_tools.values()), system_prompt=self.prompt,
                middleware=[
                    _RoutingTools(list(all_tools.values()), self.prompt, request.customer_turn),
                ],
                subagents=[], memory=None, skills=None,
                response_format=ToolStrategy(LLMRouterStepResult),
            )
            for _ in range(self.max_node_steps):
                node = self.graph.node(current)
                conversation = request.messages()
                messages.append(HumanMessage(content=json.dumps({
                    "current_node_id": current, "node_prompt": node["prompt"],
                    "result_requirement": node["result_requirement"],
                    "conversation_updates": conversation[seen:],
                }, ensure_ascii=False)))
                seen = len(conversation)
                state = {}
                for state in agent.stream(
                    {"messages": messages},
                    config={"recursion_limit": self.node_recursion_limit},
                    stream_mode="values",
                ):
                    messages = state["messages"]
                if request.customer_turn is not None:
                    status = request.customer_turn(None).status
                    if status != "active":
                        break
                result = LLMRouterStepResult.model_validate(state["structured_response"])
                steps.append({"node_id": current, **result.model_dump()})
                if result.status == "advance" and result.next_node_id not in self.node_ids:
                    raise ValueError("Unknown next_node_id.")
                if result.assistant_message:
                    if request.customer_turn is not None:
                        turn = request.customer_turn(result.assistant_message)
                        reply, status = turn.reply, turn.status
                    else:
                        reply = all_tools["ask_customer"].invoke({"message": result.assistant_message})
                        status = "active"
                    messages.append(HumanMessage(content=json.dumps({"customer_reply": reply}, ensure_ascii=False)))
                    if status != "active":
                        break
                if result.status in {"completed", "blocked"}:
                    status = result.status
                    break
                if result.status == "advance":
                    current = result.next_node_id
            else:
                status = "max_steps"
        except NodeCancelledError as error:
            raise asyncio.CancelledError() from error
        except Exception as error:
            status = "max_steps" if isinstance(error, GraphRecursionError) else "failed"
            diagnostics.update(phase="agent", exception_type=type(error).__name__, exception_message=str(error)[:1000])
            for key in ("usage", "provider_response_id"):
                if hasattr(error, key):
                    diagnostics[key] = getattr(error, key)
            if getattr(error, "retryable", True) is False:
                diagnostics["retryable"] = False
        diagnostics["end_node"] = current
        # Native scorers may deliver report.output as speech; keep internal summaries in steps.
        return AgentReport(
            execution_id=request.execution_id, status=status,
            history=tuple(messages_to_dict(messages)), diagnostics=diagnostics,
            agent_record=handle.metadata if handle is not None else None,
            usage=handle.usage if handle is not None else None,
        )
