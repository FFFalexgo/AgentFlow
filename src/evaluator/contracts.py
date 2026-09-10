"""Shared runtime contracts for the evaluator bridge.

Only these types cross module boundaries. Benchmark-native cases, environments,
simulators, trajectories, and evaluators stay inside each provider's
`PreparedCase` and never enter an `AgentRequest` or `AgentReport`.
"""

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from evaluator.tools import EvaluatorTool as Tool


class RequestDocumentSpec(BaseModel):
    """One agent-visible document supplied with a request."""

    model_config = ConfigDict(frozen=True)

    name: str
    media_type: str
    content: bytes


class AgentRequest(BaseModel):
    """Agent-visible inputs for one prepared case execution."""

    model_config = ConfigDict(frozen=True)

    execution_id: str = Field(min_length=1, pattern=r"\S")
    task_id: str = Field(min_length=1, pattern=r"\S")
    text: str = ""
    documents: tuple[RequestDocumentSpec, ...] = ()


class AgentReport(BaseModel):
    """Agent-owned outcome of one prepared case execution.

    A chat baseline returns serialized agent-visible messages in ``history``.
    The agent records its terminal status and points at the artifacts it already
    persisted (for AgentFlow: the workspace ``memory`` and ``history`` files)
    instead of copying their contents. Consumers that need usage, the tool
    trajectory, or per-node errors read them from the referenced artifacts.
    """

    model_config = ConfigDict(frozen=True)

    execution_id: str = Field(min_length=1, pattern=r"\S")
    status: str
    output: str = ""
    history: tuple[dict[str, Any], ...] = ()
    artifacts: Mapping[str, str] = Field(default_factory=dict)
    diagnostics: Mapping[str, Any] = Field(default_factory=dict)

    def read_output(self) -> str:
        """Return the agent's terminal text.

        Uses ``output`` when the agent set it directly; otherwise falls back to
        the ``memory`` artifact file (AgentFlow's terminal output). Returns an
        empty string when neither is available.
        """

        if self.output:
            return self.output
        memory = self.artifacts.get("memory")
        if memory:
            try:
                return Path(memory).read_text(encoding="utf-8")
            except OSError:
                return ""
        return ""


class BenchmarkResult(BaseModel):
    """Benchmark-owned score and diagnostics for one prepared case.

    For shared file output, native_ids includes the source case ``index`` and,
    for repeated executions, ``trial``. Other native identifiers stay intact.
    """

    model_config = ConfigDict(frozen=True)

    execution_id: str = Field(min_length=1, pattern=r"\S")
    native_ids: Mapping[str, Any] = Field(default_factory=dict)
    score: float
    score_components: Mapping[str, Any] = Field(default_factory=dict)
    terminal_reason: str = ""
    diagnostics: Mapping[str, Any] = Field(default_factory=dict)


class BenchmarkRun(BaseModel):
    """Correlated but unmerged agent and benchmark records for one run."""

    model_config = ConfigDict(frozen=True)

    benchmark_results: tuple[BenchmarkResult, ...] = ()
    agent_reports: tuple[AgentReport, ...] = ()


class Agent(ABC):
    """The system under test (AgentFlow or a baseline). Subclasses implement run."""

    @property
    def name(self) -> str:
        """Short identifier for provenance. Override to include model/version."""
        return type(self).__name__

    @abstractmethod
    async def run(
        self,
        request: AgentRequest,
        tools: Sequence[Tool],
    ) -> AgentReport:
        """Execute one prepared case and return its report."""


class PreparedCase(ABC):
    """One isolated executable case owning its live native state.

    A benchmark subclass supplies visible inputs and case-scoped tools to
    ``super().__init__`` and implements ``evaluate``. Override ``close``
    only when the case holds resources that must be released.
    """

    def __init__(
        self,
        tools: Sequence[Tool],
        *,
        text: str = "",
        documents: tuple[RequestDocumentSpec, ...] = (),
    ) -> None:
        self.text = text
        self.documents = documents
        self.tools = tools

    @abstractmethod
    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        """Score the completed run using benchmark-native logic."""

    def close(self) -> None:
        """Release case-owned resources. Safe after success or failure."""
        return None


class Benchmark(ABC):
    """A benchmark integration.

    A subclass implements ``cases``, ``task_id``, and ``prepare_case``; ``evaluate`` is
    provided and drives the shared serial loop. The `@abstractmethod` gate means
    a subclass that omits a required method cannot be instantiated.
    """

    @abstractmethod
    def cases(self) -> Iterable[Any]:
        """Yield one native case per configured execution, in a stable order."""

    @abstractmethod
    def task_id(self, case: Any) -> str:
        """Return the stable source task ID, shared by all of its trials."""

    @abstractmethod
    def prepare_case(self, case: Any) -> PreparedCase:
        """Create one isolated, ready-to-run case."""

    async def evaluate(self, agent: Agent) -> BenchmarkRun:
        """Run every case against `agent` and return correlated records."""

        # Local import avoids a contracts <-> evaluate import cycle.
        from evaluator.evaluate import evaluate as _run

        return await _run(self, agent)

