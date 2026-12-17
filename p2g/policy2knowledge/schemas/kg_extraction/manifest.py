"""Run manifest: what a run did, what it cost and what it discarded."""

from typing import Literal

from pydantic import Field

from ..common.base import SCHEMA_VERSION, Contract, SchemaVersion, Text
from ..common.source import SourceManifest


class Call(Contract):
    phase: Literal["extract", "repair", "reconcile"]
    lines: str | None
    seconds: float = Field(ge=0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None


class Discarded(Contract):
    item_id: str
    phase: Literal["extract", "repair", "reconcile"]
    reason: Text


class Failure(Contract):
    stage: str
    error_type: str
    message: str


class RunManifest(Contract):
    schema_version: SchemaVersion = SCHEMA_VERSION
    status: Literal["running", "completed", "failed"]
    code_version: str
    started_at: str
    elapsed_seconds: float = Field(ge=0)
    source: SourceManifest | None
    model: str
    settings: dict[str, str | int | float | bool | None]
    counts: dict[str, int]
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: float | None
    calls: list[Call]
    discarded: list[Discarded]
    failures: list[Failure]
