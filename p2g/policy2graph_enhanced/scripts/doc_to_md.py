#!/usr/bin/env python3
"""Convert a policy document (.docx or .html) into a UTF-8 Markdown policy.md.

Deterministic pre-step for the policy2graph_enhanced skill. The produced
Markdown is the authoritative input to `policy_graph.py prepare`. Adapted from
the doc-to-md skill in BMO-Prod/DigitalCoreAI-Workflows_71263.

Dependencies (only needed for this command): mammoth, beautifulsoup4, markdownify.
Install them with `poetry install` from `p2g/` (p2g's own venv: `p2g/.venv`).
"""

from __future__ import annotations

import argparse
import importlib
import sys
from pathlib import Path
from types import ModuleType

SUPPORTED_SUFFIXES = {".docx", ".html", ".htm"}
PASSTHROUGH_SUFFIXES = {".md", ".markdown"}
LEGACY_WORD_SUFFIXES = {".doc", ".docm"}
_DEPENDENCIES = {"mammoth": "mammoth", "bs4": "beautifulsoup4", "markdownify": "markdownify"}


class ConversionError(Exception):
    """Raised when the document cannot be converted safely."""


def _require(module: str) -> ModuleType:
    """Import a converter dependency or raise an actionable error."""

    try:
        return importlib.import_module(module)
    except ImportError as error:
        package = _DEPENDENCIES[module]
        raise ConversionError(
            f"Missing dependency: {package}. Install with: poetry install (from p2g/), then use p2g/.venv/bin/python"
        ) from error


def _collapse_blank_lines(markdown: str) -> str:
    """Strip trailing whitespace and collapse repeated blank lines."""

    cleaned: list[str] = []
    previous_blank = False
    for line in (raw.rstrip() for raw in markdown.splitlines()):
        blank = not line.strip()
        if blank and previous_blank:
            continue
        cleaned.append(line)
        previous_blank = blank
    return "\n".join(cleaned).strip() + "\n"


def html_to_markdown(html: str) -> str:
    """Convert HTML to normalized ATX-heading Markdown, dropping embedded base64 images."""

    soup = _require("bs4").BeautifulSoup(html, "html.parser")
    markdownify = _require("markdownify").markdownify

    for img in soup.find_all("img"):
        if str(img.get("src", "")).startswith("data:image"):
            img.decompose()

    content = _collapse_blank_lines(markdownify(str(soup.body or soup), heading_style="ATX"))

    # Word docs exported from Confluence can embed a second, escaped HTML page; reconvert up to its closing tag.
    mark = "</html>"
    index = content.rfind(mark)
    if index != -1:
        content = _collapse_blank_lines(markdownify(content[: index + len(mark)].lstrip(), heading_style="ATX"))
    return content


def docx_to_markdown(input_path: Path) -> str:
    """Convert a .docx file to Markdown via mammoth HTML."""

    mammoth = _require("mammoth")
    with input_path.open("rb") as handle:
        html = mammoth.convert_to_html(handle).value
    return html_to_markdown(html)


def convert(input_path: Path, output_path: Path) -> Path:
    """Convert one policy document to Markdown at output_path.

    Purpose: produce the UTF-8 Markdown policy consumed by `prepare`.
    Inputs:
    - input_path (Path): existing .docx, .html/.htm, or .md/.markdown source.
    - output_path (Path): destination .md file; missing parent directories are created.
    Outputs:
    - Path: the written Markdown path.
    Typical response: Path("<output_root>/policy.md").
    """

    input_path = input_path.expanduser().resolve()
    output_path = output_path.expanduser().resolve()
    suffix = input_path.suffix.lower()

    if not input_path.is_file():
        raise ConversionError(f"Input file not found: {input_path}")
    if suffix in LEGACY_WORD_SUFFIXES:
        raise ConversionError("Input must be saved as a .docx file first (open in MS Word and Save As .docx).")
    if suffix == ".pdf":
        raise ConversionError(
            "PDF is transcribed, not converted: use scripts/pdf_pages.py and follow references/00-pdf-transcription.md."
        )
    if suffix not in SUPPORTED_SUFFIXES | PASSTHROUGH_SUFFIXES:
        raise ConversionError("Input must be a .docx, .html, .htm, or .md file.")
    if output_path.suffix.lower() != ".md":
        raise ConversionError("Output file must have a .md extension.")
    if output_path == input_path:
        raise ConversionError(f"Refusing to overwrite the source document at {input_path}.")
    if suffix in PASSTHROUGH_SUFFIXES:
        try:
            markdown = input_path.read_text(encoding="utf-8")
        except UnicodeDecodeError as error:
            raise ConversionError(f"Markdown input is not valid UTF-8: {error}") from error
    elif suffix == ".docx":
        markdown = docx_to_markdown(input_path)
    else:
        markdown = html_to_markdown(input_path.read_text(encoding="utf-8", errors="replace"))

    if not markdown.strip():
        raise ConversionError("Conversion produced empty Markdown; check the source document.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(markdown, encoding="utf-8")
    return output_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="doc_to_md", description="Convert a .docx/.html policy document to policy.md")
    parser.add_argument("--input", required=True, type=Path, help="Path to the source .docx, .html, .htm, or .md file")
    parser.add_argument("--output", required=True, type=Path, help="Path to the output .md file, e.g. <output_root>/policy.md")
    args = parser.parse_args(argv)
    try:
        written = convert(args.input, args.output)
    except (ConversionError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote Markdown: {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
