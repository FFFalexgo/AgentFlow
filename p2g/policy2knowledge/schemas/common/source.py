"""Source document structures and the evidence locator that points into them."""

import re
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from .base import Contract, Text


class Heading(Contract):
    line: int = Field(ge=1)
    level: int = Field(ge=1, le=6)
    text: str


class SourceLine(Contract):
    number: int = Field(ge=1)
    text: str
    newline: Literal["", "\n", "\r", "\r\n"]
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)
    unit_id: str


class Unit(Contract):
    unit_id: str
    kind: Literal[
        "blank", "heading", "paragraph", "list", "table", "code",
        "front_matter", "footnote", "reference",
    ]
    start_line: int = Field(ge=1)
    end_line: int = Field(ge=1)


class SourceManifest(Contract):
    path: str
    sha256: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
    encoding: Literal["utf-8", "utf-8-sig"]
    line_count: int = Field(ge=1)
    declared_policy_id: str | None = None
    declared_version: str | None = None


class SourceIndex(Contract):
    manifest: SourceManifest
    lines: list[SourceLine]
    units: list[Unit]
    outline: list[Heading]

    def is_structural(self, number: int) -> bool:
        """Blank lines, headings and pure formatting delimiters carry no rule content."""
        line = self.lines[number - 1]
        unit = next(unit for unit in self.units if unit.unit_id == line.unit_id)
        return unit.kind in {"blank", "heading"} or bool(
            re.fullmatch(r"\s*(?:`{3,}[^`]*|~{3,}.*|---|\.\.\.|\|?[\s:|-]+\|?)?\s*", line.text)
        )


class Evidence(Contract):
    """A location in the source. The model gives `line` and `mention`; code fills the rest from the source index."""

    line: int = Field(ge=1)
    mention: Text | None = Field(default=None, description="Exact source words on this line; code finds the span.")
    span: Annotated[list[int], Field(min_length=2, max_length=2)] | None = Field(
        default=None, description="Set by code: [start, end) characters within the line. Leave null.",
    )
    unresolved: bool = Field(default=False, description="Set by code: the mention was not found exactly once. Leave false.")
    unit_id: str | None = Field(default=None, description="Set by code. Leave null.")
    heading: str | None = Field(default=None, description="Set by code: governing heading path. Leave null.")
    row: int | None = Field(default=None, ge=1, description="Set by code: table row. Leave null.")
    column: int | None = Field(default=None, ge=1, description="Set by code: table column. Leave null.")
    item: int | None = Field(default=None, ge=1, description="Set by code: list item or <br> item in a cell. Leave null.")
