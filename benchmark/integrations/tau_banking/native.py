"""Native Banking text protocol with a controlled KB_search boundary."""

import json
import sys
import random
from collections import Counter
from pathlib import Path
from time import perf_counter
from typing import Any
from unittest.mock import patch

from benchmark.integrations.native_protocol import serve, Channel, Command, check
from tau2.agent.base_agent import HalfDuplexAgent, ValidAgentInputMessage
from tau2.data_model.message import AssistantMessage, Message, MultiToolMessage, ToolCall, UserMessage
from tau2.data_model.simulation import SimulationRun, TextRunConfig
from tau2.data_model.tasks import Task
from tau2.domains.banking_knowledge import environment, retrieval
from tau2.domains.banking_knowledge.environment import get_knowledge_base, get_tasks
from tau2.evaluator import evaluator_nl_assertions as judge
from tau2.knowledge.pipeline import RetrievalResult, RetrievalTiming
from tau2.registry import registry
from tau2.runner import simulation as simulation_runner
from tau2.runner.batch import EvaluationType, run_single_task
from tau2.runner.build import _build_env_kwargs


def inventory(sources: dict[str, dict]) -> dict[str, str]:
    """Validate individual tasks, reward bases and the full public Banking scope."""
    tasks = get_tasks()
    ids = {task.id: "banking_knowledge" for task in tasks}
    bases = Counter(tuple(task.evaluation_criteria.reward_basis) for task in tasks)
    if len(ids) != 97 or bases != {("DB",): 87, ("ACTION",): 9, ("DB", "NL_ASSERTION"): 1}:
        raise ValueError("Unexpected Banking task inventory")
    docs = get_knowledge_base().documents
    if sources.keys() != docs.keys() or any(
        doc.content != sources[key]["text"] or doc.title != sources[key]["locator"]
        for key, doc in docs.items()
    ):
        raise ValueError("Banking scope differs from the frozen knowledge base")
    return ids


class Search:
    """Supply the same timed search observations during live calls and strict DB replay."""

    def __init__(self, commands: list[Command]) -> None:
        self.commands = commands
        self.position = 0
        self.documents = {}

    def retrieve(self, query: str, return_timing: bool) -> RetrievalResult:
        """Translate ordered hits into the native timed retrieval contract."""
        command = self.commands[self.position]
        self.position += 1
        if query != command.arguments["query"] or command.documents is None:
            raise ValueError("Banking retrieval replay diverged")
        self.documents = {doc["doc_id"]: doc for doc in command.documents}
        return RetrievalResult(
            results=[(doc_id, 1 / rank) for rank, doc_id in enumerate(self.documents, 1)],
            timing=RetrievalTiming(retrieval_ms=command.retrieval_ms),
        )

    def get_document_title(self, doc_id: str) -> str:
        """Expose the original public document title."""
        return self.documents[doc_id]["title"]

    def get_document_content(self, doc_id: str) -> str:
        """Expose the evidence that fit the declared retrieval budget."""
        return self.documents[doc_id]["text"]


class BankingAgent(HalfDuplexAgent):
    """Relay only native public messages and agent-owned tool definitions."""

    def __init__(self, tools: list, domain_policy: str, channel: Channel, searches: list[Command]):
        super().__init__(tools, domain_policy)
        self.channel = channel
        self.searches = searches

    def get_init_state(self, message_history: list[Message] | None = None) -> list[dict]:
        """Keep the native public opening, excluding tool history and private inputs."""
        return [
            {"role": msg.role, "content": msg.content}
            for msg in message_history or []
            if isinstance(msg, (AssistantMessage, UserMessage)) and msg.content
        ]

    def generate_next_message(
        self, message: ValidAgentInputMessage, state: list[dict],
    ) -> tuple[AssistantMessage, list[dict]]:
        """Yield exactly one assistant text or tool request to the native orchestrator."""
        if not self.channel.seq:
            if not isinstance(message, UserMessage):
                raise ValueError("Expected public customer opening")
            definitions = [tool.openai_schema["function"] for tool in self.tools]
            self.channel.send(
                "open", tools=definitions, content=message.content,
                policy=self.domain_policy, history=state,
            )
        elif isinstance(message, UserMessage):
            self.channel.send("customer", content=message.content)
        else:
            if isinstance(message, MultiToolMessage):
                (message,) = message.tool_messages
            if message.requestor != "assistant" or message.id != self.channel.call_id:
                raise ValueError("Unpaired native Banking observation")
            self.channel.send("tool", content=message.content, ok=not message.error)
        command = self.channel.receive()
        if command.name == "ask_customer":
            return AssistantMessage.text(command.arguments["message"]), state
        if command.name == "KB_search":
            self.searches.append(command)
        call = ToolCall(id=command.call_id, name=command.name, arguments=command.arguments)
        return AssistantMessage(role="assistant", tool_calls=[call]), state


def outcome(task: Task, simulation: SimulationRun) -> dict[str, Any]:
    """Reconcile reward availability, required checks and actual judge responses."""
    info = simulation.reward_info
    reason = simulation.termination_reason.name
    criteria = task.evaluation_criteria
    checks = {}
    for name in ("DB", "ACTION"):
        value = (info.reward_breakdown or {}).get(name)
        checks[name.lower()] = (
            check(value == 1 if value is not None else None)
            if name in criteria.reward_basis else "unasserted"
        )
    expected = criteria.nl_assertions or []
    results = info.nl_assertions or []
    complete = [item.nl_assertion for item in results] == expected
    for n in range(len(expected)):
        checks[f"semantic_{n}"] = check(results[n].met if complete else None)
    error = None
    if reason in {"INFRASTRUCTURE_ERROR", "UNEXPECTED_ERROR"}:
        error = "infra_error"
    elif reason in {"AGENT_STOP", "USER_STOP"}:
        if expected and not complete:
            error = "judge_error"
        elif "unavailable" in checks.values():
            error = "infra_error"
    return {
        "termination": reason, "native_score": None if error else info.reward,
        "checks": checks, "error_kind": error,
    }


def run(settings: dict, channel: Channel) -> dict:
    """Use the registered text runner with the same controlled tools in every replay."""
    episode = settings["episode"]
    task = next(t for t in get_tasks() if t.id == episode["task_id"])
    searches = []
    roles = settings["roles"]
    output = Path(settings["trace"])
    usage = []
    native_generate = judge.generate
    native_evaluate = simulation_runner.evaluate_simulation
    judge_started = False
    judge_failure = None
    native_tools = retrieval.build_tools
    environments = []

    def create_agent(tools: list, domain_policy: str, **kwargs: Any) -> BankingAgent:
        del kwargs
        return BankingAgent(tools, domain_policy, channel, searches)

    def capture_tools(*args: Any, **kwargs: Any) -> Any:
        tools = native_tools(*args, **kwargs)
        if not environments:
            environments.append(tools)
        return tools

    def grade(**kwargs: Any) -> AssistantMessage:
        nonlocal judge_started
        judge_started = True
        started = perf_counter()
        result = native_generate(**kwargs)
        usage.append({
            "role": "judge", "tokens": result.usage or {}, "cost": result.cost,
            "latency_seconds": perf_counter() - started,
        })
        answers = json.loads(result.content)["results"]
        if any(type(item["metExpectation"]) is not bool for item in answers):
            raise ValueError("Invalid native judge boolean")
        return result

    def evaluate(**kwargs: Any) -> Any:
        """Keep the DB verdict if the required language judge goes offline."""
        nonlocal judge_failure
        try:
            return native_evaluate(**kwargs)
        except Exception as exc:
            if not judge_started:
                raise
            judge_failure = type(exc).__name__
            kwargs["evaluation_type"] = EvaluationType.ENV
            return native_evaluate(**kwargs)

    registry.register_agent_factory(create_agent, "agentflow", metadata={"solo_mode": False})
    random.seed(episode["trial"])
    model_args = {"num_retries": 0}
    config = TextRunConfig(
        domain="banking_knowledge", agent="agentflow", retrieval_config="bm25",
        max_steps=settings["max_turns"], timeout=settings["timeout"], seed=None,
        llm_args_user=model_args, llm_args_agent={},
        llm_agent=roles["actor"], llm_user="openai/" + roles["simulator"],
        enforce_communication_protocol=True,
    )
    state = {
        "read_log_allowlist": sorted(_build_env_kwargs(config, task)["read_log_allowlist"]),
        "required_documents": task.required_documents, "local_seed": episode["trial"],
        "simulator": {"model": config.llm_user, **model_args},
        "judge": {"model": "openai/" + roles["judge"], **model_args},
    }
    with (
        patch.object(retrieval, "create_bm25_retrieval_pipeline", lambda **kw: Search(searches)),
        patch.object(environment, "build_tools", capture_tools),
        patch.object(judge, "DEFAULT_LLM_NL_ASSERTIONS", "openai/" + roles["judge"]),
        patch.object(judge, "DEFAULT_LLM_NL_ASSERTIONS_ARGS", model_args),
        patch.object(judge, "generate", grade),
        patch.object(simulation_runner, "evaluate_simulation", evaluate),
    ):
        simulation = run_single_task(config, task, evaluation_type=EvaluationType.ALL)
    state["judge_failure"] = judge_failure
    state["visible_documents"] = sorted({d["doc_id"] for c in searches for d in c.documents})
    state["final"] = environments[0].db.model_dump(mode="json")
    result = outcome(task, simulation)
    if result["error_kind"] == "judge_error":
        state["db_check"] = simulation.reward_info.db_check.model_dump()
        simulation.reward_info = None
    (output / "simulation.json").write_text(simulation.model_dump_json(), encoding="utf-8")
    (output / "state.json").write_text(json.dumps(state), encoding="utf-8")
    for msg in simulation.messages:
        if isinstance(msg, UserMessage):
            usage.append({
                "role": "simulator", "tokens": msg.usage or {}, "cost": msg.cost,
                "latency_seconds": msg.generation_time_seconds,
            })
    return {**result, "usage": usage}


if __name__ == "__main__":
    sys.stdout = sys.stderr
    serve("tau", inventory, run)
