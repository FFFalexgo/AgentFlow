"""tau2 interface layer.

Benchmark-specific code, outside `src/evaluator`. It inherits the bridge base
classes (`Benchmark`, `PreparedCase`) and only implements the abstract methods.
It depends on the core contracts and the local tau2 dataset — not on the tau2
Python package. From tau2 it uses just the task cases and a user-simulator LLM
call (via an injected chat model).

Scoring here is intentionally light: it checks the task's ``communicate_info``
against the agent's final output. Environment/DB-state scoring is not part of
this dependency-free layer.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from evaluator.contracts import (
    AgentReport,
    AgentRequest,
    Benchmark,
    BenchmarkResult,
    PreparedCase,
)
from evaluator.tools import EvaluatorTool

from .dataset import Tau2Task, load_tasks
from .usersim import ChatModel, UserSimulator

_GREETING = "Hello, thank you for contacting support. How can I help you today?"
_ASK_CUSTOMER = "ask_customer"


@dataclass(frozen=True, slots=True)
class Tau2Config:
    """Selection and simulator settings for a tau2 run."""

    domain: str
    task_ids: tuple[str, ...] | None = None
    num_trials: int = 1
    dataset_root: Path | None = None
    max_ask_customer: int = 20


@dataclass(frozen=True, slots=True)
class Tau2Case:
    task: Tau2Task
    trial: int

    @property
    def run_id(self) -> str:
        return f"{self.task.domain}:{self.task.id}:trial{self.trial}"


class Tau2PreparedCase(PreparedCase):
    """One isolated tau2 case: a customer simulator and the agent-visible request."""

    def __init__(self, case: Tau2Case, user: UserSimulator, *, max_ask_customer: int):
        self._case = case
        self._user = user
        self._max_ask = max_ask_customer
        self._ask_count = 0
        self._stopped = False

        opening = user.respond_to(_GREETING)
        super().__init__(
            request=AgentRequest(
                run_id=case.run_id,
                text=opening,
                limits={"max_ask_customer": max_ask_customer},
            ),
            tools=[
                EvaluatorTool(
                    name=_ASK_CUSTOMER,
                    description="Ask the customer a question and read their reply.",
                    func=self._ask_customer,
                )
            ],
        )

    def _ask_customer(self, message: str) -> str:
        if self._ask_count >= self._max_ask:
            return "The customer is no longer available to answer questions."
        self._ask_count += 1
        reply = self._user.respond_to(message)
        if self._user.is_stop(reply):
            self._stopped = True
        return reply

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        output = report.read_output()
        required = self._case.task.communicate_info
        matched = [info for info in required if info in output]
        score = 1.0 if required and len(matched) == len(required) else float(not required)
        return BenchmarkResult(
            run_id=self._case.run_id,
            native_ids={"task_id": self._case.task.id, "trial": self._case.trial},
            score=score,
            score_components={
                "communicate_matched": len(matched),
                "communicate_total": len(required),
            },
            terminal_reason="user_stop" if self._stopped else "agent_stop",
            diagnostics={"agent_status": report.status},
        )


class Tau2Benchmark(Benchmark):
    """Enumerate tau2 cases and prepare them; ``evaluate`` comes from the base."""

    def __init__(self, config: Tau2Config, chat_model: ChatModel) -> None:
        self._config = config
        self._chat_model = chat_model

    def cases(self) -> Iterator[Tau2Case]:
        tasks = load_tasks(
            self._config.domain,
            dataset_root=self._config.dataset_root,
            task_ids=self._config.task_ids,
        )
        for task in tasks:
            for trial in range(self._config.num_trials):
                yield Tau2Case(task=task, trial=trial)

    def prepare_case(self, case: Tau2Case) -> PreparedCase:
        user = UserSimulator(self._chat_model, instructions=case.task.instructions)
        return Tau2PreparedCase(
            case,
            user,
            max_ask_customer=self._config.max_ask_customer,
        )
