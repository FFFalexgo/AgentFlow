"""Optional model conversations using case-owned tool execution and recording.

The caller supplies prompts, role names, and the turn-processing callback. Benchmarks own domain state, stop markers, and reward rules.
"""

from collections.abc import Callable, Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from provider import ModelHandle, ModelMetadata, ModelSelection, ProviderSession
from provider.telemetry import UsageTotals

from evaluator.tools import EvaluatorTool, ToolCallRecord, TrajectoryMessage, build_base_tools


class ModelConversation:
    """Maintain one model's context while a case processes delivered turns and tools.

    speaker identifies this model in the shared transcript; partner identifies incoming text. Model context always uses AIMessage for speaker and HumanMessage for partner. Subclasses may override is_stop for benchmark-specific terminal text. The caller's provider session owns the fixed scoped model. This class neither closes models nor creates a session.
    """

    def __init__(
        self, system_prompt: str, *,
        process_turn: Callable[[TrajectoryMessage], tuple[TrajectoryMessage, ...]],
        provider_session: ProviderSession, model_selection: ModelSelection, scope: str,
        tools: Sequence[EvaluatorTool] = (), max_tool_turns: int = 20,
        speaker: str = "assistant", partner: str = "user",
    ) -> None:
        """Bind permitted schemas and initialize context with a caller-supplied prompt.

        Args:
            system_prompt: Complete instructions; no benchmark prompt is added here.
            process_turn: Sole execution/recording entry point, normally ToolSession.process_turn.
            provider_session: Caller-opened session, kept open through conversation and scoring.
            model_selection: Configured selection resolved in the session.
            scope: Conversation identity for the resolved model.
            tools: Visible schemas; process_turn remains responsible for permission enforcement.
            max_tool_turns: Positive maximum tool-call batches per response, with one final model invocation allowed for text.
            speaker: Transcript role for this model's replies and calls.
            partner: Transcript role for incoming text, distinct from speaker; 'tool' is reserved.
        """
        if type(max_tool_turns) is not int or max_tool_turns < 1:
            raise ValueError("Tool-turn limit must be a positive integer.")
        if speaker == partner or any(not role.strip() or role == "tool" for role in (speaker, partner)):
            raise ValueError("Conversation roles must be distinct nonempty names other than 'tool'.")
        self._model_handle: ModelHandle = provider_session.resolve(model_selection, scope=scope)
        model = self._model_handle.model
        self._model = model.bind_tools(build_base_tools(tools)) if tools else model
        self._process_turn = process_turn
        self._turns: list[BaseMessage] = [SystemMessage(content=system_prompt)]
        self.speaker, self.partner = speaker, partner
        self.max_tool_turns = max_tool_turns
        self.limit_reached = False

    @property
    def agent_record(self) -> ModelMetadata:
        """Return the fixed session-backed model's attribution."""
        return self._model_handle.metadata

    @property
    def current_usage(self) -> UsageTotals | None:
        """Return aggregate session-backed usage, including tool turns and failures."""
        return self._model_handle.usage

    @staticmethod
    def is_stop(message: str) -> bool:
        """Return whether text ends interaction; the default has no stop markers."""
        return False

    def prefill(self, history: Sequence[TrajectoryMessage]) -> None:
        """Record text-only history in both contexts without invoking models or replaying tools."""
        for message in history:
            if message.role not in {self.speaker, self.partner} or message.tool_calls or message.content is None:
                raise ValueError("Conversation prefill requires text from its two roles.")
            self._process_turn(message)
            self._turns.append(AIMessage(content=message.content) if message.role == self.speaker else HumanMessage(content=message.content))

    def respond_to(self, text: str) -> str | None:
        """Deliver text and process model tool batches until a reply or the tool-turn limit.

        Return None and set limit_reached when the budget is exhausted; do not record a synthetic reply. A stop response suppresses accompanying calls. Original call IDs, batch text, and error statuses reach the model context. Invalid responses and execution failures propagate with preceding context retained. Once exhausted, further requests return None without recording or invoking the model.
        """
        if self.limit_reached:
            return None
        self._process_turn(TrajectoryMessage(role=self.partner, content=text))
        self._turns.append(HumanMessage(content=text))
        for turn in range(self.max_tool_turns + 1):
            reply = self._model.invoke(list(self._turns))
            if not isinstance(reply, AIMessage) or reply.invalid_tool_calls:
                raise ValueError("Invalid model response/tool calls.")
            content = reply.text
            self._turns.append(reply)
            if self.is_stop(content) or not reply.tool_calls:
                self._process_turn(TrajectoryMessage(role=self.speaker, content=content))
                return content
            if turn == self.max_tool_turns:
                self.limit_reached = True
                return None
            calls = tuple(ToolCallRecord(
                id=call["id"], name=call["name"], arguments=call["args"], requestor=self.speaker,
            ) for call in reply.tool_calls)
            results = self._process_turn(TrajectoryMessage(role=self.speaker, content=content or None, tool_calls=calls))
            for result in results:
                self._turns.append(ToolMessage(
                    content=result.content, tool_call_id=result.id,
                    status="error" if result.error else "success",
                ))
        raise AssertionError("Unreachable conversation loop exit.")
