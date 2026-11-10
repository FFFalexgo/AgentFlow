"""Supply tau2 customer prompts, role mapping, and stop rules to the shared conversation loop."""

from collections.abc import Callable, Sequence
from pathlib import Path

from evaluator.interaction import ModelConversation
from evaluator.tools import EvaluatorTool, TrajectoryMessage
from provider import ModelSelection, ProviderSession

_DEFAULT_GUIDELINES = (
    Path(__file__).resolve().parents[2]
    / "dataset/tau2/data/tau2/user_simulator/simulation_guidelines.md"
)
STOP = "###STOP###"
TRANSFER = "###TRANSFER###"
OUT_OF_SCOPE = "###OUT-OF-SCOPE###"
_STOP_TOKENS = (STOP, TRANSFER, OUT_OF_SCOPE)


def load_guidelines(path: Path | None = None) -> str:
    """Read UTF-8 guidelines, defaulting to the dataset's text simulation guidelines."""
    return (path or _DEFAULT_GUIDELINES).read_text(encoding="utf-8")


class UserSimulator(ModelConversation):
    """Use the shared loop with tau2's user role, private scenario, and termination markers."""

    def __init__(
        self, instructions: str, *,
        process_turn: Callable[[TrajectoryMessage], tuple[TrajectoryMessage, ...]],
        provider_session: ProviderSession, model_selection: ModelSelection, scope: str,
        guidelines: str | None = None,
        tools: Sequence[EvaluatorTool] = (),
        max_tool_turns: int = 20,
    ) -> None:
        """Configure the native customer prompt and shared model conversation.

        Args:
            instructions: Private scenario instructions describing the customer's situation and goal.
            process_turn: Case-owned ToolSession entry point for recording and domain execution.
            guidelines: Customer behavior guidelines; None loads the default dataset text guidelines. The case supplies tool-aware guidelines when needed.
            tools: Already-filtered customer tool definitions. Execution is delegated to process_turn, which enforces availability and validates arguments.
            max_tool_turns: Maximum tool-call batches per response; one batch may contain multiple calls.
            provider_session: Caller-opened session owning the conversation model.
            model_selection: Simulator selection resolved in the session.
            scope: Fixed conversation identity.
        """
        instructions_text = guidelines if guidelines is not None else load_guidelines()
        system_prompt = f"{instructions_text}\n\n<scenario>\n{instructions}\n</scenario>"
        super().__init__(
            system_prompt, process_turn=process_turn, tools=tools,
            max_tool_turns=max_tool_turns, speaker="user", partner="assistant",
            provider_session=provider_session, model_selection=model_selection, scope=scope,
        )

    @staticmethod
    def is_stop(message: str) -> bool:
        """Check for any case-sensitive STOP, TRANSFER, or OUT-OF-SCOPE marker in text."""
        return any(token in message for token in _STOP_TOKENS)

    def prefill(self, history: list[dict]) -> None:
        """Convert validated native text history into shared conversation records."""
        super().prefill(tuple(TrajectoryMessage(role=m["role"], content=m["content"]) for m in history))

    def respond_to(self, agent_message: str) -> str:
        """Return customer text or tau2's existing availability message on tool-turn exhaustion."""
        reply = super().respond_to(agent_message)
        return "Customer tool-turn limit reached." if reply is None else reply
