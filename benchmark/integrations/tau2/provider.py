"""Tau2 cases own live databases and tools; the shared evaluator owns execution."""

import json
import tomllib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import wraps
from pathlib import Path

from evaluator.contracts import (
    AgentReport, Benchmark, BenchmarkResult, ConversationMessage, ConversationTurn, PreparedCase,
)
from evaluator.tools import EvaluatorTool, ToolSession, TrajectoryMessage
from langchain_core.tools import ToolException
from provider import ModelSelection, ProviderSession

from .dataset import Tau2Task, _DEFAULT_DATASET_ROOT, load_tasks, validate_native_task
from .scoring import score_task
from .tools import discover_tools, get_tool_class
from .usersim import UserSimulator, load_guidelines

_GREETING = "Hello, thank you for contacting support. How can I help you today?"


@dataclass(frozen=True, slots=True)
class Tau2Config:
    """Task selection and bounded customer conversation settings."""
    domain: str
    task_ids: tuple[str, ...] | None = None
    num_trials: int = 1
    dataset_root: Path | None = None
    max_ask_customer: int = 40
    task_split: str | None = None
    max_user_tool_turns: int = 20

    def __post_init__(self):
        if any(type(n) is not int or n < 1 for n in (self.num_trials, self.max_ask_customer, self.max_user_tool_turns)):
            raise ValueError("Trial and conversation limits must be positive integers.")


@dataclass(frozen=True, slots=True)
class Tau2Case:
    task: Tau2Task
    trial: int


def initialize_state(task: Tau2Task, dataset_root: Path) -> dict[str, object]:
    """Load fresh domain databases and apply private task setup in source order."""
    from tau2.domains.retail.data_model import RetailDB
    from tau2.domains.telecom.data_model import TelecomDB
    from tau2.domains.telecom.user_data_model import TelecomUserDB
    from tau2.utils.pydantic_utils import update_pydantic_model_with_dict
    from tau2.domains.telecom.sync import sync_telecom

    models = {"retail": {"agent": (RetailDB, "db.json")}, "telecom": {
        "agent": (TelecomDB, "db.toml"), "simulator": (TelecomUserDB, "user_db.toml"),
    }}
    if task.domain not in models:
        raise ValueError("Unsupported native domain.")
    objects = {}
    initial = task.raw.get("initial_state") or {}
    patches = initial.get("initialization_data") or {}
    for role, (model, filename) in models[task.domain].items():
        path = dataset_root / "domains" / task.domain / filename
        text = path.read_text(encoding="utf-8")
        db = model.model_validate(json.loads(text) if path.suffix == ".json" else tomllib.loads(text))
        patch = patches.get("agent_data" if role == "agent" else "user_data")
        if patch is not None:
            db = update_pydantic_model_with_dict(db, patch)
        objects[role] = get_tool_class(task.domain, role)(db)
    if patches.get("user_data") is not None and "simulator" not in objects:
        raise ValueError("This domain has no customer database.")
    for call in initial.get("initialization_actions") or []:
        role = "agent" if call["env_type"] == "assistant" else "simulator"
        getattr(objects[role], call["func_name"])(**call["arguments"])
        if task.domain == "telecom":
            sync_telecom(objects["agent"], objects["simulator"])
    if task.domain == "telecom":
        sync_telecom(objects["agent"], objects["simulator"])
    return objects


class Tau2PreparedCase(PreparedCase):
    """An isolated case with a live tool surface and a private scoring transcript."""

    def __init__(
        self, case: Tau2Case, config: Tau2Config, *,
        provider_session: ProviderSession,
        model_selections: Mapping[str, ModelSelection],
    ) -> None:
        self._case, self._config = case, config
        self._provider_session = provider_session
        self._model_selections = dict(model_selections)
        if "simulator" not in self._model_selections:
            raise ValueError("Tau2 requires a simulator selection.")
        self._root = config.dataset_root or _DEFAULT_DATASET_ROOT
        self._ask_count = 0
        self._stopped = False
        self._limit = False
        self._evaluated = False
        self._tool_types = {}
        self._objects = {}
        domain_tools: dict[str, list[EvaluatorTool]] = {}
        validate_native_task(case.task)
        criteria = case.task.raw.get("evaluation_criteria") or {}
        if "NL_ASSERTION" in criteria.get("reward_basis", ["DB", "COMMUNICATE"]) and criteria.get("nl_assertions") and (
            "judge" not in self._model_selections
        ):
            raise ValueError("This task requires a judge selection.")
        self._objects = initialize_state(case.task, self._root)
        for role, instance in self._objects.items():
            discovered = discover_tools(instance)
            self._tool_types.update({t.name: t.func.__tool_type__.value for t in discovered})
            if role == "simulator":
                allowed = case.task.raw.get("user_tools")
                if allowed is not None:
                    if set(allowed) - {t.name for t in discovered}:
                        raise ValueError("Unknown customer tool restriction.")
                    discovered = [t for t in discovered if t.name in allowed]
            requestor = "assistant" if role == "agent" else "user"
            domain_tools[requestor] = [self._bind_domain_tool(tool) for tool in discovered]
        if "simulator" not in self._objects and case.task.raw.get("user_tools"):
            raise ValueError("This domain has no customer tools.")
        self._session = ToolSession(domain_tools, before_turn=self._check_interaction)
        self.trajectory = self._session.trajectory
        customer_tools = domain_tools.get("user", [])
        guidelines_name = (
            "simulation_guidelines_tools.md" if customer_tools else "simulation_guidelines.md"
        )
        guidelines = self._root / "user_simulator" / guidelines_name
        self._user = UserSimulator(
            case.task.instructions, guidelines=load_guidelines(guidelines),
            process_turn=self._session.process_turn,
            tools=customer_tools, max_tool_turns=config.max_user_tool_turns,
            provider_session=provider_session,
            model_selection=self._model_selections["simulator"],
            scope=f"tau2/{case.task.domain}/{case.task.id}/trial/{case.trial}/simulator",
        )
        self._user.prefill((case.task.raw.get("initial_state") or {}).get("message_history") or [])
        ask_customer = EvaluatorTool(
            name="ask_customer",
            description=(
                "Send one message to the customer and return their reply. This is the only way "
                "the customer receives anything: plain text in your response is never delivered. "
                "Use it for every question, instruction, confirmation request, and status update."
            ),
            func=self._ask_customer,
        )
        super().__init__(text="", tools=[
            ask_customer,
            *(self._session.wrap_tool("assistant", tool.name) for tool in domain_tools["assistant"]),
        ])

    def open(self) -> None:
        """Generate the customer opening after the shared loop owns this case."""
        opening = self._user.respond_to(_GREETING)
        self._stopped = self._user.is_stop(opening)
        self.text = (
            f"Help the customer with their {self._case.task.domain} support request. "
            "Use ask_customer for customer communication and requests for missing information."
        )

    def conversation(self) -> tuple[ConversationMessage, ...]:
        """Expose delivered dialogue from the scoring transcript, excluding private device activity."""
        with self._session.lock:
            return tuple(
                ConversationMessage(role=message.role, content=message.content)
                for message in self.trajectory
                if message.role in {"assistant", "user"} and not message.tool_calls and message.content is not None
            )

    def _bind_domain_tool(self, tool: EvaluatorTool) -> EvaluatorTool:
        """Keep native business-error classification and telecom synchronization around each call.

        The shared ToolSession validates arguments, records calls/results, and serializes execution. Synchronization belongs here because native calls may mutate state before failing; it runs for both roles in that case too. Synchronization errors remain fatal rather than becoming recoverable tool results.
        """
        @wraps(tool.func)
        def execute(**arguments) -> object:
            try:
                return tool.func(**arguments)
            except ValueError as error:
                raise ToolException(str(error)) from error
            finally:
                if self._case.task.domain == "telecom":
                    from tau2.domains.telecom.sync import sync_telecom
                    try:
                        sync_telecom(self._objects["agent"], self._objects["simulator"])
                    except Exception as error:
                        raise RuntimeError("Telecom synchronization failed.") from error
        return EvaluatorTool(
            name=tool.name, description=tool.description,
            func=execute, args_schema=tool.args_schema,
        )

    def _check_interaction(self) -> None:
        """Reject delivered turns and domain calls after native customer termination or limits."""
        if self._stopped or self._limit or self._user.limit_reached:
            raise ValueError("The customer interaction has ended.")

    def _ask_customer(self, message: str) -> str:
        with self._session.lock:
            if self._stopped or self._session.closed or self._limit or self._user.limit_reached:
                return "The customer is no longer available to answer questions."
            if self._ask_count >= self._config.max_ask_customer:
                self._limit = True
                return "The customer is no longer available to answer questions."
            self._ask_count += 1
            try:
                reply = self._user.respond_to(message)
            except Exception as error:
                self._session.execution_error = type(error).__name__
                raise
            self._stopped = self._user.is_stop(reply)
            return reply

    def customer_turn(self, message: str | None) -> ConversationTurn:
        """Deliver baseline speech through the existing customer session, or read its status."""
        with self._session.lock:
            reply = None
            if self._stopped:
                return ConversationTurn(status="completed")
            if self._limit or self._user.limit_reached or self._ask_count >= self._config.max_ask_customer:
                return ConversationTurn(status="max_turns")
            if message is not None:
                reply = self._ask_customer(message)
                if self._user.limit_reached:
                    reply = None
                if self._ask_count >= self._config.max_ask_customer:
                    self._limit = True
            status = "completed" if self._stopped else "max_turns" if self._limit or self._user.limit_reached else "active"
            return ConversationTurn(reply=reply, status=status)

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        """Score the completed live state and delivered conversation using tau2 reward rules."""
        if self._session.execution_error:
            raise RuntimeError("Case execution failed: " + self._session.execution_error)
        if not self._evaluated and report.output and not (self._stopped or self._limit or self._user.limit_reached):
            self.trajectory.append(TrajectoryMessage(role="assistant", content=report.output))
        self._evaluated = True
        if self._stopped:
            termination = "user_stop"
        elif self._limit or self._user.limit_reached or report.status in {"max_steps", "max_turns"}:
            termination = "max_steps"
        elif report.status == "completed":
            termination = "agent_stop"
        else:
            termination = "agent_error"
        task = self._case.task
        criteria = task.raw.get("evaluation_criteria")
        dbs = dict(actual_agent_db=None, reference_agent_db=None, actual_user_db=None, reference_user_db=None)
        assertions = []
        reference_errors = []
        needs_state = criteria is not None and (
            criteria.get("actions") is not None or criteria.get("env_assertions") is not None
        )
        if termination in {"user_stop", "agent_stop"} and needs_state:
            reference = initialize_state(task, self._root)
            reference_methods = {role: {tool.name: tool for tool in discover_tools(instance)} for role, instance in reference.items()}
            for i, action in enumerate(criteria.get("actions") or []):
                role = "agent" if action.get("requestor", "assistant") == "assistant" else "simulator"
                try:
                    method = reference_methods[role][action["name"]]
                    try:
                        method.func(**method.args_schema.model_validate(action["arguments"]).model_dump())
                    finally:
                        if task.domain == "telecom":
                            from tau2.domains.telecom.sync import sync_telecom
                            sync_telecom(reference["agent"], reference["simulator"])
                except Exception as error:
                    reference_errors.append({"index": i, "exception_type": type(error).__name__})
            for role, label in (("agent", "agent"), ("simulator", "user")):
                if role in self._objects:
                    dbs[f"actual_{label}_db"] = json.dumps(self._objects[role].db.model_dump(), sort_keys=True, default=str)
                    dbs[f"reference_{label}_db"] = json.dumps(reference[role].db.model_dump(), sort_keys=True, default=str)
            for assertion in criteria.get("env_assertions") or []:
                role = "agent" if assertion["env_type"] == "assistant" else "simulator"
                result = getattr(self._objects[role], assertion["func_name"])(**assertion["arguments"])
                if type(result) is not bool:
                    raise ValueError("State assertion must return a boolean.")
                assertions.append(result == assertion.get("assert_value", True))
        result = score_task(
            task, report, tuple(self.trajectory),
            assertion_results=tuple(assertions), tool_types=self._tool_types,
            termination=termination, **dbs,
            provider_session=self._provider_session,
            judge_selection=self._model_selections.get("judge"),
        )
        if reference_errors:
            result = result.model_copy(update={"diagnostics": {**result.diagnostics, "reference_errors": reference_errors}})
        return result

    def close(self) -> None:
        self._session.close()
        self._objects.clear()


class Tau2Benchmark(Benchmark):
    """Supply native cases, identity, and diagnostics to the shared lifecycle."""

    def __init__(
        self, config: Tau2Config, *,
        provider_session: ProviderSession,
        model_selections: Mapping[str, ModelSelection],
    ) -> None:
        super().__init__(provider_session=provider_session, model_selections=model_selections)
        if "simulator" not in self.model_selections:
            raise ValueError("Tau2 requires a simulator selection.")
        self._config = config

    def cases(self) -> Iterator[Tau2Case]:
        tasks = load_tasks(
            self._config.domain, dataset_root=self._config.dataset_root,
            task_ids=self._config.task_ids, task_split=self._config.task_split,
        )
        for task in tasks:
            for trial in range(self._config.num_trials):
                yield Tau2Case(task, trial)

    def task_id(self, case: Tau2Case) -> str:
        return case.task.id

    def native_ids(self, case: Tau2Case) -> dict[str, str | int | None]:
        """Preserve source identity even if case preparation fails."""
        return {"index": case.task.index, "task_id": case.task.id, "trial": case.trial}

    def prepare_case(self, case: Tau2Case) -> PreparedCase:
        return Tau2PreparedCase(
            case, self._config,
            provider_session=self.provider_session, model_selections=self.model_selections,
        )

    def finalize_result(
        self, case: Tau2Case, prepared: Tau2PreparedCase | None, result: BenchmarkResult,
    ) -> BenchmarkResult:
        """Complete every native result before the shared loop closes case state.

        Supply defaults for unevaluated components and serialize the available conversation once. Calculated rewards, checks, completeness, and failure diagnostics take precedence over defaults; an early-termination zero remains a complete evaluation. Preparation failures use an empty trajectory and no unvalidated criteria.
        """
        # Criteria are trusted only after a prepared case was returned successfully.
        criteria = case.task.raw.get("evaluation_criteria") if prepared else None
        components = dict(
            scoring_mode="native", native_evaluation_complete=False,
            reward_basis=criteria.get("reward_basis", ["DB", "COMMUNICATE"]) if criteria is not None else None,
            environment_reward=None, db_reward=None, action_reward=None,
            communicate_reward=None, nl_reward=None, db_match=None, checks=[],
        )
        components.update(result.score_components)
        diagnostic = dict(result.diagnostics)
        diagnostic.update(
            trajectory_version=1,
            trajectory=[m.model_dump(mode="json") for m in prepared.trajectory] if prepared else [],
            native_termination=diagnostic.get("native_termination", "user_stop" if prepared and prepared._stopped else "agent_error" if diagnostic.get("phase") == "agent" else None),
        )
        if prepared is not None:
            diagnostic["simulator"] = {
                "agent_record": prepared._user.agent_record.model_dump(mode="json", exclude_none=True),
                "usage": prepared._user.current_usage,
            }
        return result.model_copy(update={"diagnostics": diagnostic, "score_components": components})
