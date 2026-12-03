"""Freeze UTF-8 policy bytes into lossless physical lines with Markdown context."""

import hashlib
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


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


def _physical_lines(text: str) -> list[tuple[str, str]]:
    # str.splitlines also splits Unicode separators, which are not physical newlines.
    return [
        (match[1], match[2])
        for match in re.finditer(r"([^\r\n]*)(\r\n|\r|\n|$)", text)
        if match[0]
    ]


def index_source(path: Path, content: bytes | None = None) -> SourceIndex:
    """Index unchanged bytes; Markdown structure is a navigation hint only."""
    data = path.read_bytes() if content is None else content
    encoding = "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8"
    text = data.decode(encoding)
    if not text.strip():
        raise ValueError("Policy is empty")
    physical = _physical_lines(text)
    lines: list[SourceLine] = []
    units: list[Unit] = []
    outline: list[Heading] = []
    fence: str | None = None
    front_matter = False
    declared: dict[str, list[str]] = {}
    offset = 0
    previous_kind = ""
    for number, (raw, newline) in enumerate(physical, 1):
        stripped = raw.strip()
        fence_match = re.match(r"^\s{0,3}(`{3,}|~{3,})", raw)
        heading_match = re.match(r"^ {0,3}(#{1,6})[ \t]+(.+?)\s*#*\s*$", raw)
        setext = (
            number < len(physical)
            and bool(stripped)
            and bool(re.fullmatch(r" {0,3}(?:=+|-+)\s*", physical[number][0]))
        )
        if number == 1 and stripped == "---":
            front_matter = True
            kind = "front_matter"
        elif front_matter:
            kind = "front_matter"
            if stripped in {"---", "..."}:
                front_matter = False
            else:
                field = re.fullmatch(
                    r"""(policy_id|version):[ \t]+("[^"]+"|'[^']+'|[A-Za-z0-9][A-Za-z0-9._/-]*)[ \t]*""",
                    raw,
                )
                if field:
                    declared.setdefault(field[1], []).append(field[2].strip().strip("\"'"))
        elif fence:
            kind = "code"
            if re.fullmatch(rf"\s{{0,3}}{re.escape(fence[0])}{{{len(fence)},}}\s*", raw):
                fence = None
        elif fence_match:
            fence = fence_match[1]
            kind = "code"
        elif heading_match or setext:
            level = len(heading_match[1]) if heading_match else (
                1 if physical[number][0].strip().startswith("=") else 2
            )
            outline.append(Heading(line=number, level=level, text=heading_match[2] if heading_match else stripped))
            kind = "heading"
        elif previous_kind == "heading" and re.fullmatch(r" {0,3}(?:=+|-+)\s*", raw):
            kind = "heading"
        elif not stripped:
            kind = "blank"
        elif re.match(r"^\s*\[\^[^]]+\]:", raw):
            kind = "footnote"
        elif re.match(r"^\s*\[[^]]+\]:", raw):
            kind = "reference"
        elif "|" in raw:
            kind = "table"
        elif re.match(r"^\s*(?:[-+*]|\d+[.)])\s+", raw):
            kind = "list"
        elif raw[:1].isspace() and previous_kind in {"list", "footnote"}:
            kind = previous_kind
        else:
            kind = "paragraph"
        # Adjacent paragraph introductions belong with the following list.
        if kind == "list" and previous_kind == "paragraph":
            units[-1].kind = "list"
        if not units or units[-1].kind != kind or kind == "heading":
            units.append(Unit(unit_id=f"U{len(units) + 1}", kind=kind, start_line=number, end_line=number))
        else:
            units[-1].end_line = number
        lines.append(SourceLine(
            number=number, text=raw, newline=newline, char_start=offset,
            char_end=offset + len(raw), unit_id=units[-1].unit_id,
        ))
        offset += len(raw) + len(newline)
        previous_kind = kind

    def declared_value(name: str) -> str | None:
        values = declared.get(name, [])
        return values[0] if not front_matter and len(set(values)) == 1 else None

    return SourceIndex(
        manifest=SourceManifest(
            path=str(path), sha256=hashlib.sha256(data).hexdigest(),
            encoding=encoding, line_count=len(lines),
            declared_policy_id=declared_value("policy_id"),
            declared_version=declared_value("version"),
        ),
        lines=lines, units=units, outline=outline,
    )
