"""User simulator for the tau2 interface layer.

Dependency-free: it uses an injected chat model rather than tau2's LLM stack.
The system prompt reuses tau2's user-simulation guidelines (from the dataset)
plus the task's scenario instructions, matching tau2's half-duplex behaviour and
stop tokens.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

_DEFAULT_GUIDELINES = (
    Path(__file__).resolve().parents[2]
    / "dataset"
    / "tau2"
    / "data"
    / "tau2"
    / "user_simulator"
    / "simulation_guidelines.md"
)

STOP = "###STOP###"
TRANSFER = "###TRANSFER###"
OUT_OF_SCOPE = "###OUT-OF-SCOPE###"
_STOP_TOKENS = (STOP, TRANSFER, OUT_OF_SCOPE)

_SYSTEM_TEMPLATE = "{guidelines}\n\n<scenario>\n{instructions}\n</scenario>"


@runtime_checkable
class ChatModel(Protocol):
    """A minimal chat interface the caller supplies (no tau2/litellm dependency).

    Given a system prompt and an ordered list of ``{"role", "content"}`` turns
    (roles ``"user"``/``"assistant"``), return the assistant's next message text.
    """

    def __call__(self, system: str, messages: Sequence[dict[str, str]]) -> str:
        ...


def load_guidelines(path: Path | None = None) -> str:
    """Load the tau2 user-simulation guidelines text from the dataset."""

    return (path or _DEFAULT_GUIDELINES).read_text(encoding="utf-8")


class UserSimulator:
    """Half-duplex customer simulator over an injected chat model.

    The simulator plays the customer. From its perspective the tau2 agent is the
    other party, so the recorded roles are flipped: agent turns are ``user`` to
    the model, and the simulated customer's replies are ``assistant``.
    """

    def __init__(
        self,
        chat_model: ChatModel,
        instructions: str,
        *,
        guidelines: str | None = None,
    ) -> None:
        self._model = chat_model
        self._system = _SYSTEM_TEMPLATE.format(
            guidelines=guidelines if guidelines is not None else load_guidelines(),
            instructions=instructions,
        )
        self._turns: list[dict[str, str]] = []

    @staticmethod
    def is_stop(message: str) -> bool:
        return any(token in message for token in _STOP_TOKENS)

    def respond_to(self, agent_message: str) -> str:
        """Advance the conversation given the agent's latest message."""

        self._turns.append({"role": "user", "content": agent_message})
        reply = self._model(self._system, self._turns)
        self._turns.append({"role": "assistant", "content": reply})
        return reply
