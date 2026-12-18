"""Run in a dedicated native interpreter. Only public turns cross the actor boundary."""

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class Command(BaseModel):
    """One serialized tool attempt in a single native episode."""

    model_config = ConfigDict(extra="forbid", strict=True)
    execution_id: str
    seq: int = Field(gt=0)
    call_id: str = Field(min_length=1)
    name: str
    arguments: dict[str, Any]
    documents: list[dict] | None = None
    retrieval_ms: float | None = None


class Channel:
    """Serialize one native response per call and reject stale or duplicated writes."""

    def __init__(self, execution_id: str) -> None:
        self.execution_id = execution_id
        self.seq = 0
        self.call_id = ""
        self.seen: set[str] = set()

    def send(self, event: str, **values: Any) -> None:
        """Return an observation with its originating identity."""
        payload = dict(
            event=event, execution_id=self.execution_id, seq=self.seq,
            call_id=self.call_id, **values,
        )
        print(json.dumps(payload, allow_nan=False), file=sys.__stdout__, flush=True)

    def receive(self) -> Command:
        """Validate identity before touching the business environment."""
        command = Command.model_validate_json(input())
        if (
            command.execution_id != self.execution_id
            or command.seq != self.seq + 1
            or command.call_id in self.seen
        ):
            raise ValueError("Unexpected native tool call identity")
        self.seq = command.seq
        self.call_id = command.call_id
        self.seen.add(command.call_id)
        return command


def check(value: bool | None) -> str:
    """Keep missing grading evidence distinct from failed checks."""
    return {True: "pass", False: "fail", None: "unavailable"}[value]


def serve(dataset: str, inventory: Callable, run: Callable) -> None:
    """Run only this worker's inventory or one isolated attempt."""
    settings = json.loads(input())
    if settings["dataset"] != dataset:
        raise ValueError("Unexpected native dataset")
    episode = settings.get("episode")
    channel = Channel(episode["execution_id"] if episode else "")
    if episode is None:
        sources = {
            row["doc_id"]: row
            for row in map(json.loads, Path(settings["sources"]).read_text("utf-8").splitlines())
        }
        channel.send("inventory", tasks=inventory(sources))
    else:
        result = run(settings, channel)
        channel.send("finished", **result)
