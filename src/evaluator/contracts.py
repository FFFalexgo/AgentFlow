"""Shared runtime contracts for the evaluator bridge.

Only these types cross module boundaries. Benchmark-native cases, environments,
simulators, trajectories, and evaluators stay inside each provider's
`PreparedCase` and never enter an `AgentRequest` or `AgentReport`.
"""

import json
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, model_validator

from evaluator.tools import EvaluatorTool as Tool
from evaluator.tools import index_tools
from provider import ModelMetadata, ModelSelection, ProviderSession
from provider.telemetry import UsageTotals


class RequestDocumentSpec(BaseModel):
    """One agent-visible document supplied with a request.

    Provide exactly one source: inline ``content`` bytes, or a ``source_path``
    the executor reads lazily. A path-valued document is passed to the executor
    as an ephemeral (non-retained) document whose metadata carries ``source_path``.
    """

    model_config = ConfigDict(frozen=True)

    name: str
    media_type: str
    content: bytes | None = None
    source_path: Path | None = None

    @model_validator(mode="after")
    def _require_one_source(self) -> "RequestDocumentSpec":
        """Require exactly one of inline content or a source path."""
        if (self.content is None) == (self.source_path is None):
            raise ValueError("Provide exactly one of content or source_path.")
        return self

    def read_bytes(self) -> bytes:
        """Return the document bytes from inline content or the source path."""
        if self.content is not None:
            return self.content
        assert self.source_path is not None
        return self.source_path.read_bytes()


class ConversationMessage(BaseModel):
    """One delivered, agent-visible dialogue message; no private prompts or tool records."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    role: Literal["user", "assistant"]
    content: str


_CONVERSATION = TypeAdapter(tuple[ConversationMessage, ...])


class ConversationTurn(BaseModel):
    """Public reply and case-owned termination status for automatic text delivery."""

    model_config = ConfigDict(frozen=True, strict=True, extra="forbid")

    reply: str | None = None
    status: Literal["active", "completed", "max_turns"] = "active"


class AgentRequest(BaseModel):
    """Agent-visible task instructions, public dialogue, and attachments for one execution.

    Text is a brief task description; policy rules belong to the agent's graph or configured system prompt. Conversation supplies only delivered public messages, independently of that text and the benchmark's private scoring state.
    """

    model_config = ConfigDict(frozen=True)

    execution_id: str = Field(min_length=1, pattern=r"\S")
    task_id: str = Field(min_length=1, pattern=r"\S")
    text: str = ""
    documents: tuple[RequestDocumentSpec, ...] = ()
    conversation: Callable[[], Sequence[ConversationMessage]] | None = Field(default=None, exclude=True, repr=False)
    customer_turn: Callable[[str | None], ConversationTurn] | None = Field(default=None, exclude=True, repr=False)

    def messages(self, mode: Literal["latest", "full"] = "full") -> list[dict[str, str]]:
        """Read current public dialogue and select node-entry context without changing history.

        Static request text precedes the selected dialogue. Full includes every visible message; latest includes only the most recent user message and relies on agent working memory for earlier facts. The optional callback is execution-only, must have no side effects, and stays valid until the case closes. Its messages are validated on every read; private tool records and system instructions are not accepted as dialogue.
        """
        if mode not in {"latest", "full"}:
            raise ValueError("Conversation mode must be latest or full.")
        dialogue = _CONVERSATION.validate_python(tuple(self.conversation())) if self.conversation else ()
        if mode == "latest":
            latest = next((message for message in reversed(dialogue) if message.role == "user"), None)
            dialogue = (latest,) if latest is not None else ()
        messages = [{"role": "user", "content": self.text}] if self.text else []
        return messages + [message.model_dump() for message in dialogue]


class AgentReport(BaseModel):
    """Agent-owned outcome of one prepared case execution.

    A chat baseline returns serialized agent-visible messages in ``history``. AgentFlow records its terminal status and references its existing workspace ``memory`` and ``history`` files. Read scoring inputs through the report's methods; other consumers can read the referenced artifacts for usage and per-node errors.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    execution_id: str = Field(min_length=1, pattern=r"\S")
    status: str
    output: str = ""
    history: tuple[dict[str, Any], ...] = ()
    artifacts: Mapping[str, str] = Field(default_factory=dict)
    diagnostics: Mapping[str, Any] = Field(default_factory=dict)
    agent_record: ModelMetadata | None = None
    usage: UsageTotals | None = None

    def read_scoring_response(self) -> str:
        """Read explicit output or the last completed summary, without a memory fallback."""
        output = self.output
        if not output and self.artifacts.get("history"):
            history = json.loads(Path(self.artifacts["history"]).read_text(encoding="utf-8"))
            summaries = [entry["result"]["summary"] for entry in history["entries"] if entry["status"] == "completed" and entry.get("result")]
            output = summaries[-1] if summaries else ""
        return output

    def read_tool_calls(self) -> list[dict[str, Any]]:
        """Read attempted calls, including rejected arguments and unavailable tool names.

        Baselines return LangChain messages; AgentFlow persists raw messages per node attempt. Missing audit records fail evaluation rather than silently treating unrecorded attempts as absent. These traces establish attempts only, never successful business operations.
        """
        messages = list(self.history)
        if self.artifacts.get("history"):
            history_path = Path(self.artifacts["history"])
            history = json.loads(history_path.read_text(encoding="utf-8"))
            for entry in history["entries"]:
                if entry["agent_record"] is not None:
                    path = history_path.parent / "audit/trajectories" / f"{entry['node_id']}-{entry['attempt']}.json"
                    messages.extend(json.loads(path.read_text(encoding="utf-8")))
        if not messages:
            raise ValueError("Agent call history is required to check forbidden attempts.")
        calls = []
        for message in messages:
            data = message.get("data", message)
            if data.get("type", message.get("type")) == "ai":
                for field in ("tool_calls", "invalid_tool_calls"):
                    calls.extend(data.get(field, []))
        return calls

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

    Native identifiers are benchmark-owned metadata. Optional numeric ``index`` and ``trial`` retain the legacy output layout; records without an index use their execution ID.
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
    ``super().__init__`` and implements ``evaluate``. Override ``open`` for initialization that must happen after the loop owns the case, and ``close`` for resource cleanup.
    """

    customer_turn: Callable[[str | None], ConversationTurn] | None = None
    """Optional baseline text delivery, replacing the model-visible ask_customer tool.

    Calling with None reads status without sending text or invoking a model. Calling with text delivers one assistant turn and returns only its public customer reply and termination status. The case owns budgets and transcript recording; native objects never cross this boundary. AgentFlow continues to use its existing communication tool.
    """

    def __init__(
        self,
        tools: Sequence[Tool],
        *,
        text: str = "",
        documents: tuple[RequestDocumentSpec, ...] = (),
    ) -> None:
        """Store visible inputs and an ordered, validated tuple of bound tools."""
        self.text = text
        self.documents = documents
        self.tools: tuple[Tool, ...] = tuple(index_tools(tools).values())

    def open(self) -> None:
        """Finish initialization after the loop takes ownership; default no-op.

        The loop calls this before building the agent request. If opening fails, the returned case remains available for result finalization and cleanup. Resources allocated before prepare_case returns remain that method's responsibility.
        """
        return None

    def conversation(self) -> Sequence[ConversationMessage]:
        """Return current agent-visible dialogue; nonconversational cases return no messages.

        Override with a read-only view of the case's existing records, including its initial dialogue and subsequently delivered exchanges. Exclude private scenario instructions, grading inputs, and simulator-only tool activity. The shared loop keeps this source available throughout agent execution.
        """
        return ()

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

    The evaluator constructs every benchmark with the attempt's ``provider_session`` and
    ``model_selections`` and keeps them here. Benchmarks that need secondary models resolve
    them from the session in distinct scopes; others ignore both. Both are optional so a
    benchmark can still be built only to enumerate its selection.
    """

    def __init__(
        self, *, provider_session: ProviderSession | None = None,
        model_selections: Mapping[str, ModelSelection] | None = None,
    ) -> None:
        self.provider_session = provider_session
        self.model_selections = dict(model_selections or {})

    @abstractmethod
    def cases(self) -> Iterable[Any]:
        """Yield one native case per configured execution, in a stable order."""

    @abstractmethod
    def task_id(self, case: Any) -> str:
        """Return the stable source task ID, shared by all of its trials."""

    def native_ids(self, case: Any) -> Mapping[str, JsonValue]:
        """Return optional JSON identifiers to preserve before preparation.

        The loop retains these values on every result without interpreting their benchmark-specific meaning. If task_id is supplied here, it must agree with task_id(case). No source index or trial is required.
        """
        return {}

    @abstractmethod
    def prepare_case(self, case: Any) -> PreparedCase:
        """Create an isolated case; the loop then calls its open method."""

    def finalize_result(
        self, case: Any, prepared: PreparedCase | None, result: BenchmarkResult,
    ) -> BenchmarkResult:
        """Attach benchmark diagnostics once, before case cleanup.

        Called on success and ordinary failures, with prepared=None if preparation never returned a case. The default preserves the result. Overrides must retain execution and captured native identifiers; this hook does not retry execution or scoring. A hook failure is recorded as a secondary diagnostic on the original result.
        """
        return result

    async def evaluate(self, agent: Agent) -> BenchmarkRun:
        """Run every case against `agent` and return correlated records."""

        # Local import avoids a contracts <-> evaluate import cycle.
        from evaluator.evaluate import evaluate as _run

        return await _run(self, agent)
