"""Deterministic evidence resolution: turn a model-given line and mention into a verified source location."""

import re
from typing import TypeVar

from pydantic import BaseModel

from ..schemas.common.source import Evidence, SourceIndex


T = TypeVar("T")
LIST_MARKER = re.compile(r"^\s*(?:[-+*]|\d+[.)])\s+")
LINE_BREAK = re.compile(r"<br\s*/?>", re.IGNORECASE)


def heading_path(index: SourceIndex, line: int) -> str | None:
    """Headings that govern a line, outermost first, e.g. 'Policy > 1.2 Documents'."""
    stack: list[tuple[int, str]] = []
    for heading in index.outline:
        if heading.line > line:
            break
        stack = [(level, text) for level, text in stack if level < heading.level]
        stack.append((heading.level, heading.text))
    return " > ".join(text for _, text in stack) or None


def _table_position(text: str, start: int) -> tuple[int, int | None]:
    """Column of a character in a Markdown table row, and its <br> item within the cell (None without <br>)."""
    pipes = [m.start() for m in re.finditer(r"(?<!\\)\|", text)]
    before = [p for p in pipes if p < start]
    column = max(len(before) + (0 if text.lstrip().startswith("|") else 1), 1)
    cell_start = before[-1] + 1 if before else 0
    cell_end = next((p for p in pipes if p >= start), len(text))
    breaks = [m.start() for m in LINE_BREAK.finditer(text, cell_start, cell_end)]
    return column, (sum(b < start for b in breaks) + 1 if breaks else None)


def resolve_evidence(index: SourceIndex, evidence: Evidence) -> Evidence:
    """Fill span, unit, heading, table position and list item. Model-supplied values are never trusted.

    A mention that is not found exactly once leaves the span empty and sets `unresolved`.
    """
    if not 1 <= evidence.line <= len(index.lines):
        return evidence
    source = index.lines[evidence.line - 1]
    unit = next(u for u in index.units if u.unit_id == source.unit_id)
    found = (
        [m.span() for m in re.finditer(re.escape(evidence.mention), source.text, re.IGNORECASE)]
        if evidence.mention else []
    )
    span = list(found[0]) if len(found) == 1 else None
    row = column = item = None
    if unit.kind == "table":
        row = source.number - unit.start_line + 1
        if span is not None:
            column, item = _table_position(source.text, span[0])
    elif unit.kind == "list":
        item = sum(
            1 for n in range(unit.start_line, source.number + 1) if LIST_MARKER.match(index.lines[n - 1].text)
        ) or None
    return evidence.model_copy(update={
        "span": span, "unresolved": bool(evidence.mention) and span is None, "unit_id": unit.unit_id,
        "heading": heading_path(index, evidence.line), "row": row, "column": column, "item": item,
    })


def resolve_all(index: SourceIndex, value: T) -> T:
    """Resolve every Evidence nested in a model, list or dict, returning a copy."""
    if isinstance(value, Evidence):
        return resolve_evidence(index, value)  # type: ignore[return-value]
    if isinstance(value, BaseModel):
        return value.model_copy(update={
            name: resolve_all(index, getattr(value, name)) for name in type(value).model_fields
        })  # type: ignore[return-value]
    if isinstance(value, list):
        return [resolve_all(index, v) for v in value]  # type: ignore[return-value]
    return value
