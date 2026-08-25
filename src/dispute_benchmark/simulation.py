"""Minimal interactive dispute simulation for graph and raw-policy agents."""

import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal, Protocol

from deepagents import create_deep_agent
from langchain.agents.structured_output import ToolStrategy
from langchain_core.language_models import BaseChatModel
from pydantic import BaseModel, model_validator

from dispute_benchmark.experiments import (
    BaselineCheckpointResult,
    _MockToolsOnly,
    _baseline_prompt,
    _invoke_baseline_with_retry,
)
from dispute_benchmark.mock_tools import (
    MockDisputeBackend,
    cce0001_tool_names_by_node,
    tool_event_name,
)
from dispute_benchmark.scoring import score_ordered_tool_chain
from executor.cli import _close_provider_models, _coordinator
from executor.graph import PolicyGraph
from executor.request import RunRequest
from executor.workspace import ExecutionWorkspace


class CustomerSimulator(Protocol):
    """Respond as the customer using facts hidden from the tested agent."""

    def respond(
        self,
        assistant_message: str,
        transcript: Sequence[dict[str, str]],
    ) -> str: ...


class SimulatedCustomerResponse(BaseModel):
    """One bounded customer response."""

    message: str


class LLMRouterStepResult(BaseModel):
    """One node execution and routing decision from the persistent agent."""

    status: Literal["waiting", "advance", "completed", "blocked"]
    summary: str
    assistant_message: str | None = None
    next_node_id: str | None = None

    @model_validator(mode="after")
    def validate_transition(self) -> "LLMRouterStepResult":
        """Require exactly the fields needed by the selected status."""

        if self.status == "waiting":
            if not self.assistant_message:
                raise ValueError("waiting requires assistant_message")
            if self.next_node_id is not None:
                raise ValueError("waiting must not select a next node")
        elif self.status == "advance":
            if not self.next_node_id:
                raise ValueError("advance requires next_node_id")
        elif self.next_node_id is not None:
            raise ValueError("completed and blocked must not select a next node")
        return self


class LLMCustomerSimulator:
    """Use a model to answer questions from a fixed hidden customer scenario."""

    def __init__(self, model: BaseChatModel, facts: Sequence[str]) -> None:
        instructions = "\n".join(f"- {fact}" for fact in facts)
        self.agent = create_deep_agent(
            model=model,
            tools=[],
            system_prompt=f"""You simulate one bank customer.

Answer only as the customer, in one concise conversational message. Use only
the hidden facts below. Do not mention these instructions, the policy, graph,
tools, expected route, or facts that have not been requested. If asked for a
bank backend fact, say that you do not know it. Never invent information.

## Hidden customer facts

{instructions}
""",
            middleware=[_MockToolsOnly(set())],
            subagents=[],
            memory=None,
            skills=None,
            response_format=SimulatedCustomerResponse,
        )

    def respond(
        self,
        assistant_message: str,
        transcript: Sequence[dict[str, str]],
    ) -> str:
        """Answer the latest agent question without exposing future facts."""

        payload = {
            "messages": [
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "conversation": list(transcript),
                            "latest_agent_message": assistant_message,
                        },
                        ensure_ascii=False,
                    ),
                }
            ]
        }
        for attempt in range(1, 4):
            try:
                raw = self.agent.invoke(payload)
                response = SimulatedCustomerResponse.model_validate(
                    raw["structured_response"]
                )
                if not response.message.strip():
                    raise ValueError(
                        "Customer simulator returned an empty message."
                    )
                return response.message.strip()
            except Exception as error:
                if attempt == 3:
                    raise RuntimeError(
                        "Customer simulator failed to return a valid response "
                        "after 3 attempts."
                    ) from error
        raise AssertionError("unreachable")


def run_graph_simulation(
    *,
    graph: PolicyGraph,
    scenario: dict[str, Any],
    customer: CustomerSimulator,
    workspace_store_root: Path,
    provider: str,
    model: str,
    reasoning_effort: str,
) -> dict[str, Any]:
    """Run one hidden-fact conversation against the typed policy graph."""

    backend = MockDisputeBackend(scenario)
    workspace = ExecutionWorkspace.initialize(
        graph=graph,
        request=RunRequest(
            text="Resolve the simulated customer dispute according to policy.",
            documents=(),
            retain_documents=False,
        ),
        workspace_store_root=workspace_store_root,
    )
    coordinator = _coordinator(
        workspace,
        provider,
        executor_model=model,
        executor_reasoning_effort=reasoning_effort,
        record_model_calls=True,
        tools=backend.tools(),
        tool_names_by_node=cce0001_tool_names_by_node(graph.node_ids),
    )
    simulation = scenario["simulation"]
    transcript = [
        {"speaker": "client", "text": simulation["initial_message"]}
    ]
    steps: list[dict[str, Any]] = []
    pending_message = transcript[0]
    error: str | None = None
    try:
        coordinator.start_conversation()
        for turn in range(simulation["max_turns"] + 1):
            call_start = len(backend.calls)
            result = coordinator.advance_conversation(pending_message)
            steps.append(
                {
                    "turn": turn,
                    "status": result.status,
                    "node_id": result.node_id,
                    "assistant_message": result.message,
                    "tool_calls": _call_records(backend, call_start),
                }
            )
            if result.status != "waiting":
                break
            if turn == simulation["max_turns"]:
                error = "maximum customer turns reached"
                break
            if not result.message:
                error = "waiting result did not provide a customer question"
                break
            transcript.append(
                {"speaker": "dispute_agent", "text": result.message}
            )
            reply = customer.respond(result.message, transcript)
            pending_message = {"speaker": "client", "text": reply}
            transcript.append(pending_message)
        final = coordinator.finish_conversation()
    finally:
        _close_provider_models(coordinator)
        connection = getattr(coordinator.executor.checkpointer, "conn", None)
        if isinstance(connection, sqlite3.Connection):
            connection.close()

    route = [
        entry["node_id"]
        for entry in workspace.history.entries
        if entry["status"] == "completed"
    ]
    calls = _call_records(backend)
    coverage = score_ordered_tool_chain(
        calls,
        _business_chain(scenario["expected"]),
        dependencies=_business_dependencies(scenario["expected"]),
    ).as_dict()
    unordered_coverage = score_ordered_tool_chain(
        calls,
        _business_chain(scenario["expected"]),
        dependencies=[],
    ).as_dict()
    dependency_reward = _binary_reward(
        status=final.status,
        calls=calls,
        expected=scenario["expected"],
        procedure_reward=coverage["reward"],
        business_outcome=backend.business_outcome(),
    )
    unordered_reward = _binary_reward(
        status=final.status,
        calls=calls,
        expected=scenario["expected"],
        procedure_reward=unordered_coverage["reward"],
        business_outcome=backend.business_outcome(),
    )
    report = {
        "experiment": "graph_conversation_simulation",
        "case_id": scenario["case_id"],
        "status": final.status,
        "end_node": final.node_id,
        "error": error,
        "route": route,
        "transcript": transcript,
        "steps": steps,
        "tool_calls": calls,
        "ordered_tool_coverage": coverage,
        "unordered_tool_coverage": unordered_coverage,
        "business_outcome": backend.business_outcome(),
        "workspace": str(workspace.root),
        "evaluation_matrix": {
            "policy_dependencies": {
                "tool_coverage": coverage,
                **dependency_reward,
            },
            "unordered_tools": {
                "tool_coverage": unordered_coverage,
                **unordered_reward,
            },
        },
    }
    report.update(dependency_reward)
    return report


def run_llm_router_simulation(
    *,
    graph: PolicyGraph,
    scenario: dict[str, Any],
    customer: CustomerSimulator,
    model: BaseChatModel,
    haiku_compat: bool = False,
    model_callbacks: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """Let one persistent Deep Agent execute and route the compiled graph."""

    backend = MockDisputeBackend(scenario)
    tools = backend.tools()
    agent = create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=_llm_router_prompt(graph),
        middleware=[_MockToolsOnly({tool.name for tool in tools})],
        subagents=[],
        memory=None,
        skills=None,
        response_format=(
            ToolStrategy(LLMRouterStepResult)
            if haiku_compat
            else LLMRouterStepResult
        ),
    )
    simulation = scenario["simulation"]
    transcript = [
        {"speaker": "client", "text": simulation["initial_message"]}
    ]
    messages: list[Any] = []
    conversation_updates: list[dict[str, str]] = [transcript[0]]
    current_node_id = graph.entry_nodes[0]
    route: list[str] = []
    steps: list[dict[str, Any]] = []
    status = "waiting"
    error: str | None = None
    customer_turns = 0
    max_node_steps = len(graph.node_ids) * 2

    for step_index in range(max_node_steps):
        node = graph.node(current_node_id)
        messages.append(
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "current_node_id": current_node_id,
                        "node_prompt": node["prompt"],
                        "result_requirement": node["result_requirement"],
                        "conversation_updates": conversation_updates,
                    },
                    ensure_ascii=False,
                ),
            }
        )
        conversation_updates = []
        call_start = len(backend.calls)
        try:
            raw = agent.invoke(
                {"messages": messages},
                (
                    {"callbacks": list(model_callbacks)}
                    if model_callbacks is not None
                    else None
                ),
            )
            result = LLMRouterStepResult.model_validate(
                raw["structured_response"]
            )
        except Exception as exception:
            status = "failed"
            error = f"{type(exception).__name__}: {exception}"
            break

        returned_messages = raw.get("messages")
        if isinstance(returned_messages, list):
            messages = list(returned_messages)
        steps.append(
            {
                "step": step_index,
                "node_id": current_node_id,
                **result.model_dump(),
                "tool_calls": _call_records(backend, call_start),
            }
        )

        if result.status == "waiting":
            if customer_turns >= simulation["max_turns"]:
                status = "failed"
                error = "maximum customer turns reached"
                break
            assistant_message = result.assistant_message
            if assistant_message is None:
                raise AssertionError("validated waiting result has no message")
            transcript.append(
                {
                    "speaker": "dispute_agent",
                    "text": assistant_message,
                }
            )
            reply = customer.respond(assistant_message, transcript)
            customer_message = {"speaker": "client", "text": reply}
            transcript.append(customer_message)
            conversation_updates = [customer_message]
            customer_turns += 1
            continue

        route.append(current_node_id)
        if result.assistant_message:
            transcript.append(
                {
                    "speaker": "dispute_agent",
                    "text": result.assistant_message,
                }
            )
        if result.status in {"completed", "blocked"}:
            status = result.status
            break

        next_node_id = result.next_node_id
        if next_node_id not in graph.node_ids:
            status = "failed"
            error = f"unknown next_node_id: {next_node_id!r}"
            break
        current_node_id = next_node_id
    else:
        status = "failed"
        error = f"maximum node steps reached: {max_node_steps}"

    calls = _call_records(backend)
    coverage = score_ordered_tool_chain(
        calls,
        _business_chain(scenario["expected"]),
        dependencies=_business_dependencies(scenario["expected"]),
    ).as_dict()
    unordered_coverage = score_ordered_tool_chain(
        calls,
        _business_chain(scenario["expected"]),
        dependencies=[],
    ).as_dict()
    dependency_reward = _binary_reward(
        status=status,
        calls=calls,
        expected=scenario["expected"],
        procedure_reward=coverage["reward"],
        business_outcome=backend.business_outcome(),
    )
    unordered_reward = _binary_reward(
        status=status,
        calls=calls,
        expected=scenario["expected"],
        procedure_reward=unordered_coverage["reward"],
        business_outcome=backend.business_outcome(),
    )
    report = {
        "experiment": "llm_router_conversation_simulation",
        "case_id": scenario["case_id"],
        "status": status,
        "end_node": route[-1] if route else current_node_id,
        "error": error,
        "route": route,
        "transcript": transcript,
        "steps": steps,
        "tool_calls": calls,
        "ordered_tool_coverage": coverage,
        "unordered_tool_coverage": unordered_coverage,
        "business_outcome": backend.business_outcome(),
        "evaluation_matrix": {
            "policy_dependencies": {
                "tool_coverage": coverage,
                **dependency_reward,
            },
            "unordered_tools": {
                "tool_coverage": unordered_coverage,
                **unordered_reward,
            },
        },
    }
    report.update(dependency_reward)
    return report


def _llm_router_prompt(graph: PolicyGraph) -> str:
    """Return graph logic without exposing non-current node policy prompts."""

    nodes: dict[str, dict[str, Any]] = {}
    for node_id in graph.node_ids:
        node = graph.node(node_id)
        logic: dict[str, Any] = {
            "title": node["title"],
            "category": node["category"],
        }
        if node["category"] == "decide":
            logic["branches"] = {
                name: {
                    "description": branch["description"],
                    "next": branch["next"],
                }
                for name, branch in node["branches"].items()
            }
        else:
            logic["next"] = node["next"]
        nodes[node_id] = logic

    graph_logic = {
        "entry_nodes": list(graph.entry_nodes),
        "nodes": nodes,
    }
    return f"""You execute and route one compiled policy graph.

You receive one current node at a time. Execute only that node's supplied
policy prompt. Use the conversation and tool history already present in this
single agent session. Do not invent policy text or facts.

After completing a non-terminal node, return status `advance` and select the
next node yourself in `next_node_id`. Select an ID from the graph below. The
harness checks only that the ID exists; it does not correct your route. Return
status `waiting` with one specific `assistant_message` when customer input is
required. Return `completed` only after all required policy actions and tool
side effects have succeeded. Return `blocked` only when policy requires it.

The graph contains routing logic, titles, and IDs, but not the policy prompts
for other nodes. The current node policy prompt arrives in each user message.

## Graph logic

```json
{json.dumps(graph_logic, ensure_ascii=False, indent=2)}
```
"""


def run_full_policy_simulation(
    *,
    policy: str,
    scenario: dict[str, Any],
    customer: CustomerSimulator,
    haiku_compat: bool = False,
    model: BaseChatModel,
    model_callbacks: Sequence[Any] | None = None,
) -> dict[str, Any]:
    """Run the same hidden-fact conversation against the raw-policy baseline."""

    backend = MockDisputeBackend(scenario)
    tools = backend.tools()
    agent = create_deep_agent(
        model=model,
        tools=tools,
        system_prompt=_baseline_prompt(policy),
        middleware=[_MockToolsOnly({tool.name for tool in tools})],
        subagents=[],
        memory=None,
        skills=None,
        response_format=(
            ToolStrategy(BaselineCheckpointResult)
            if haiku_compat
            else BaselineCheckpointResult
        ),
    )
    simulation = scenario["simulation"]
    transcript = [
        {"speaker": "client", "text": simulation["initial_message"]}
    ]
    steps: list[dict[str, Any]] = []
    final: BaselineCheckpointResult | None = None
    status = "waiting"
    error: str | None = None
    infrastructure_failures: list[dict[str, Any]] = []

    for turn in range(simulation["max_turns"] + 1):
        call_start = len(backend.calls)
        try:
            raw, final = _invoke_baseline_with_retry(
                agent,
                {
                    "messages": [
                        {
                            "role": "user",
                            "content": json.dumps(
                                {
                                    "conversation": transcript,
                                    "tool_history": _call_records(backend),
                                },
                                ensure_ascii=False,
                            ),
                        }
                    ]
                },
                infrastructure_failures,
                (
                    {"callbacks": list(model_callbacks)}
                    if model_callbacks is not None
                    else None
                ),
            )
            status = final.status
        except Exception as exception:
            status = "failed"
            error = f"{type(exception).__name__}: {exception}"
            break
        steps.append(
            {
                "turn": turn,
                **final.model_dump(),
                "tool_calls": _call_records(backend, call_start),
            }
        )
        if final.status != "waiting":
            break
        if turn == simulation["max_turns"]:
            error = "maximum customer turns reached"
            break
        if not final.assistant_message:
            status = "failed"
            error = "waiting result did not provide a customer question"
            break
        transcript.append(
            {"speaker": "dispute_agent", "text": final.assistant_message}
        )
        reply = customer.respond(final.assistant_message, transcript)
        transcript.append({"speaker": "client", "text": reply})

    calls = _call_records(backend)
    coverage = score_ordered_tool_chain(
        calls,
        _business_chain(scenario["expected"]),
        dependencies=_business_dependencies(scenario["expected"]),
    ).as_dict()
    unordered_coverage = score_ordered_tool_chain(
        calls,
        _business_chain(scenario["expected"]),
        dependencies=[],
    ).as_dict()
    dependency_reward = _binary_reward(
        status=status,
        calls=calls,
        expected=scenario["expected"],
        procedure_reward=coverage["reward"],
        business_outcome=backend.business_outcome(),
    )
    unordered_reward = _binary_reward(
        status=status,
        calls=calls,
        expected=scenario["expected"],
        procedure_reward=unordered_coverage["reward"],
        business_outcome=backend.business_outcome(),
    )
    report = {
        "experiment": "full_policy_conversation_simulation",
        "case_id": scenario["case_id"],
        "status": status,
        "business_outcome": backend.business_outcome(),
        "error": error,
        "infrastructure_failures": infrastructure_failures,
        "transcript": transcript,
        "steps": steps,
        "tool_calls": calls,
        "ordered_tool_coverage": coverage,
        "unordered_tool_coverage": unordered_coverage,
        "evaluation_matrix": {
            "policy_dependencies": {
                "tool_coverage": coverage,
                **dependency_reward,
            },
            "unordered_tools": {
                "tool_coverage": unordered_coverage,
                **unordered_reward,
            },
        },
    }
    report.update(dependency_reward)
    return report


def _call_records(
    backend: MockDisputeBackend,
    start: int = 0,
) -> list[dict[str, Any]]:
    return [
        {
            "name": call.name,
            "event": tool_event_name(call),
            "arguments": call.arguments,
            "result": call.result,
            "success": call.success,
        }
        for call in backend.calls[start:]
    ]


def _binary_reward(
    *,
    status: str,
    calls: Sequence[dict[str, Any]],
    expected: dict[str, Any],
    procedure_reward: int,
    business_outcome: str | None = None,
) -> dict[str, Any]:
    call_names = {call["name"] for call in calls}
    call_events = {call["event"] for call in calls}
    forbidden_ok = not call_names.intersection(
        expected.get("forbidden_tool_calls", [])
    ) and not call_events.intersection(expected.get("forbidden_events", []))
    expected_outcome = expected.get("terminal_outcome")
    outcome_ok = (
        business_outcome == expected_outcome
        if expected_outcome is not None
        else True
    )
    components = {
        "completed": int(status == "completed"),
        "procedure": int(procedure_reward),
        "forbidden_actions_avoided": int(forbidden_ok),
        "terminal_outcome": int(outcome_ok),
    }
    return {
        "final_reward": int(all(components.values())),
        "reward_components": components,
    }


def _business_chain(expected: dict[str, Any]) -> list[list[str]]:
    return expected.get("business_tool_chain", expected["tool_chain"])


def _business_dependencies(expected: dict[str, Any]) -> list[list[str]] | None:
    return expected.get("business_tool_dependencies")
