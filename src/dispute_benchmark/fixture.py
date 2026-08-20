"""Load tab-separated production dispute conversations without guidance leakage."""

import re
from dataclasses import dataclass
from pathlib import Path

GUIDANCE_CODE = re.compile(r"\bG(\d+)\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ConversationCheckpoint:
    """Transcript messages observed before one online evaluation checkpoint."""

    checkpoint_id: str
    messages: tuple[dict[str, str], ...]


def load_checkpoints(path: Path) -> tuple[ConversationCheckpoint, ...]:
    """Group transcript rows when the production guidance state changes."""

    groups: list[tuple[tuple[str, ...], list[dict[str, str]]]] = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(),
        start=1,
    ):
        if not line.strip() or line.startswith("Time\tSpeaker\t"):
            continue
        columns = line.split("\t", 3)
        if len(columns) != 4:
            if groups:
                continue
            raise ValueError(
                f"{path}:{line_number} requires four tab-separated columns."
            )
        timestamp, speaker, transcript, guidance = columns
        role = _role(speaker, path=path, line_number=line_number)
        codes = tuple(GUIDANCE_CODE.findall(guidance))
        if not codes:
            if not groups:
                raise ValueError(
                    f"{path}:{line_number} has no guidance checkpoint."
                )
            codes = groups[-1][0]
        message = {
            "speaker": role,
            "text": transcript.strip(),
            "timestamp": timestamp.strip(),
        }
        if groups and groups[-1][0] == codes:
            groups[-1][1].append(message)
        else:
            groups.append((codes, [message]))

    if not groups:
        raise ValueError(f"{path} contains no conversation rows.")
    return tuple(
        ConversationCheckpoint(
            checkpoint_id="_".join(f"G{code}" for code in codes),
            messages=tuple(messages),
        )
        for codes, messages in groups
    )


def _role(speaker: str, *, path: Path, line_number: int) -> str:
    normalized = speaker.strip().lower()
    if normalized == "agent":
        return "dispute_agent"
    if normalized == "customer":
        return "client"
    if normalized == "[transfer]":
        return "operational_event"
    raise ValueError(
        f"{path}:{line_number} has unsupported speaker {speaker!r}."
    )
