"""Case-owned dispute tools, customer conversation, and deterministic evaluation."""

from collections.abc import Iterable, Mapping, Sequence
from contextvars import Token
from typing import Annotated, Any

from langchain_core.tools import ToolException
from pydantic import Field
from provider import ModelSelection, ProviderSession

from evaluator import (
    Agent, AgentReport, BaselineDeepAgent, Benchmark, BenchmarkResult,
    BenchmarkRun, ConversationMessage, EvaluatorTool, ModelConversation,
    PreparedCase, ToolSession, TrajectoryMessage,
)

from .dataset import DisputeCase
from .scoring import score_case
from .tool_context import ToolInvoker, bind_case_tools, reset_case_tools
from .tools import TOOL_NAMES, DisputeTools

PACKAGE_TOOL_NAMES = (*TOOL_NAMES, "ask_customer")

CUSTOMER_PROMPT = """You simulate one bank customer.

Answer only as the customer, in one concise conversational message. Use only
the hidden facts below. Do not mention these instructions, the policy, graph,
tools, expected route, or facts that have not been requested. If asked for a
bank backend fact, say that you do not know it. Never invent information.

## Hidden customer facts

{instructions}
"""


class SmartDisputeBenchmark(Benchmark):
    """Run selected source cases with fresh backend and conversation state per trial."""

    def __init__(
        self, cases: Sequence[DisputeCase], *,
        provider_session: ProviderSession, model_selections: Mapping[str, ModelSelection],
        num_trials: int = 1, max_ask_customer: int = 40,
    ) -> None:
        super().__init__(provider_session=provider_session, model_selections=model_selections)
        if "simulator" not in self.model_selections:
            raise ValueError("Smart Dispute requires a simulator selection.")
        if not cases or num_trials < 1:
            raise ValueError("Select cases and a positive number of trials.")
        if type(max_ask_customer) is not int or max_ask_customer < 1:
            raise ValueError("max_ask_customer must be a positive integer.")
        self.tasks = tuple(cases)
        self.num_trials = num_trials
        self.max_ask_customer = max_ask_customer
        self._baseline_tools = False

    async def evaluate(self, agent: Agent) -> BenchmarkRun:
        """Expose direct case tools only while evaluating the baseline agent."""
        self._baseline_tools = isinstance(agent, BaselineDeepAgent)
        try:
            return await super().evaluate(agent)
        finally:
            self._baseline_tools = False

    def cases(self) -> Iterable[tuple[DisputeCase, int]]:
        """Enumerate selected cases and independent trials in caller order."""
        return ((case, trial) for case in self.tasks for trial in range(self.num_trials))

    def task_id(self, case: tuple[DisputeCase, int]) -> str:
        """Keep descriptive source slugs out of agent prompts and workspace paths."""
        return str(case[0].index)

    def native_ids(self, case: tuple[DisputeCase, int]) -> dict[str, str | int]:
        """Keep source identity and policy version in private result metadata."""
        task, trial = case
        return {"benchmark": "smart_dispute", "task_id": str(task.index), "index": task.index,
                "trial": trial, "source_case_id": task.case_id, "policy_version": task.policy_version}

    def prepare_case(self, case: tuple[DisputeCase, int]) -> "SmartDisputePreparedCase":
        """Create isolated business state and customer context for one trial."""
        return SmartDisputePreparedCase(
            case[0],
            provider_session=self.provider_session, simulator_selection=self.model_selections["simulator"],
            scope=f"smart_dispute/{case[0].index}/trial/{case[1]}/simulator",
            max_ask_customer=self.max_ask_customer,
            expose_direct_tools=self._baseline_tools,
        )

    def finalize_result(
        self, case: tuple[DisputeCase, int], prepared: "SmartDisputePreparedCase | None", result: BenchmarkResult,
    ) -> BenchmarkResult:
        """Retain delivered dialogue, backend evidence, and failure details on every exit."""
        trajectory = prepared.session.trajectory if prepared is not None else ()
        tool_results = [message for message in trajectory if message.role == "tool"]
        failures = {}
        if prepared is not None:
            if prepared.simulator_error:
                failures["simulator_error"] = prepared.simulator_error
            if prepared.customer_limit_reached:
                failures["customer_turn_limit_error"] = "Customer turn budget exhausted."
        return result.model_copy(update={
            "score_components": {"native_evaluation_complete": False, **result.score_components,
                                 "tool_call_count": len(tool_results),
                                 "successful_tool_calls": sum(not message.error for message in tool_results)},
            "diagnostics": {
                **result.diagnostics,
                **failures,
                "trajectory": [message.model_dump(mode="json") for message in trajectory],
                "max_customer_turns": self.max_ask_customer,
                "customer_turns": prepared.customer_turns if prepared is not None else 0,
                "customer_limit_reached": prepared.customer_limit_reached if prepared is not None else False,
                "business_outcome": prepared.backend.business_outcome() if prepared is not None else None,
                **({"simulator": {
                    "agent_record": prepared.customer.agent_record.model_dump(mode="json", exclude_none=True),
                    "usage": prepared.customer.current_usage,
                }} if prepared is not None else {}),
            },
        })


class SmartDisputePreparedCase(PreparedCase):
    """Expose public dialogue and tools while retaining private facts and scoring criteria."""

    def __init__(
        self,
        case: DisputeCase,
        *,
        provider_session: ProviderSession,
        simulator_selection: ModelSelection,
        scope: str,
        max_ask_customer: int = 40,
        expose_direct_tools: bool = False,
    ) -> None:
        self.case = case
        self.max_ask_customer = max_ask_customer
        self.backend = DisputeTools(case.backend)
        self.session = ToolSession({"assistant": self.backend.tools()})
        self.customer_turns = 0
        self.customer_limit_reached = False
        self.simulator_error: str | None = None
        self._tool_context_token: Token[ToolInvoker | None] | None = None
        instructions = "\n".join(f"- {fact}" for fact in case.simulation["customer_facts"])
        self.customer = ModelConversation(
            CUSTOMER_PROMPT.format(instructions=instructions),
            process_turn=self.session.process_turn, speaker="user", partner="assistant", max_tool_turns=1,
            provider_session=provider_session, model_selection=simulator_selection, scope=scope,
        )
        direct_tools = (
            EvaluatorTool(
                name="ask_customer",
                description=(
                    "Send one message to the customer and return their reply. This is the only way "
                    "the customer receives anything: plain text in your response is never delivered. "
                    "Use it for every question, instruction, confirmation request, and status update."
                ),
                func=self.ask_customer,
            ),
            *(self.session.wrap_tool("assistant", name) for name in TOOL_NAMES),
        ) if expose_direct_tools else ()
        super().__init__(direct_tools, text=(
            "Use ask_customer to deliver questions, explanations, instructions, and confirmation requests."
        ))

    def open(self) -> None:
        """Publish only the opening message, without invoking the simulator."""
        if self._tool_context_token is not None:
            raise RuntimeError("Case tools are already bound.")
        self._tool_context_token = bind_case_tools(self._invoke_tool)
        self.customer.prefill((TrajectoryMessage(role="user", content=self.case.simulation["initial_message"]),))

    def _invoke_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        if name == "ask_customer":
            return self.ask_customer(**arguments)
        try:
            tool = self.session.wrap_tool("assistant", name)
        except KeyError as error:
            raise RuntimeError(
                f"Smart Dispute case tool is unavailable: {name}"
            ) from error
        return tool.func(**arguments)

    def conversation(self) -> tuple[ConversationMessage, ...]:
        """Return delivered public text, excluding private prompts and backend records."""
        with self.session.lock:
            return tuple(ConversationMessage(role=message.role, content=message.content)
                         for message in self.session.trajectory
                         if message.role in {"user", "assistant"} and message.content
                         and message.content.strip() and not message.tool_calls)

    def ask_customer(self, message: Annotated[str, Field(min_length=1)]) -> str:
        """Deliver one customer exchange, bounded by the configured turn budget."""
        with self.session.lock:
            if self.session.closed:
                raise ValueError("Case is closed.")
            if not message.strip():
                raise ToolException("Supply a nonempty customer message.")
            if self.simulator_error:
                raise RuntimeError("Customer simulator previously failed.")
            if self.customer_turns >= self.max_ask_customer:
                self.customer_limit_reached = True
                raise ToolException("Customer turn limit reached.")
            self.customer_turns += 1
            try:
                reply = self.customer.respond_to(message)
                if reply is None or not reply.strip():
                    raise ValueError("Customer simulator returned no usable reply.")
            except Exception as error:
                self.simulator_error = type(error).__name__
                raise RuntimeError("Customer simulator failed.") from error
            return reply

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        """Keep simulator/runtime failures separate from valid incorrect outcomes."""
        if self.session.execution_error or self.simulator_error:
            raise RuntimeError("Case tool or customer execution failed.")
        if self.customer_limit_reached:
            return BenchmarkResult(
                execution_id=report.execution_id, score=0.0, terminal_reason="customer_turn_limit",
                score_components={"native_evaluation_complete": False},
            )
        return score_case(report, self.case.expected, self.session.trajectory, self.backend.business_outcome())

    def close(self) -> None:
        """Disable case tools; model cleanup belongs to the shared evaluator."""
        try:
            self.session.close()
            self.tools = ()
        finally:
            if self._tool_context_token is not None:
                reset_case_tools(self._tool_context_token)
                self._tool_context_token = None
