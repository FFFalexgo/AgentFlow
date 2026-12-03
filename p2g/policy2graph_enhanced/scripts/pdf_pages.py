#!/usr/bin/env python3
"""Dump each page of a policy PDF as text and a PNG image for agent transcription.

Coding agents cannot read a PDF file directly: viewing one returns compressed
bytes. This helper writes what the agent can read: the PDF text layer per page
(`page-NNN.txt`) and a rendered page image (`page-NNN.png`), plus a
`pages.json` manifest. It never modifies the source PDF.

Dependencies: pypdfium2, Pillow. Install with `poetry install` from `p2g/`.
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

# Pages with fewer extracted characters than this are flagged as likely scanned (image-only).
LOW_TEXT_CHARS = 20


class PdfPagesError(Exception):
    """Raised when the PDF cannot be dumped safely."""


def _require(module: str, package: str) -> ModuleType:
    try:
        return importlib.import_module(module)
    except ImportError as error:
        raise PdfPagesError(
            f"Missing dependency: {package}. Install with: poetry install (from p2g/), then use p2g/.venv/bin/python"
        ) from error


def dump_pages(pdf_path: Path, output_dir: Path, scale: float = 2.0) -> dict[str, Any]:
    """Write per-page text and PNG files and return the manifest.

    Purpose: give the transcribing agent readable page text and page images.
    Inputs:
    - pdf_path (Path): existing .pdf file.
    - output_dir (Path): directory for page files; created when missing, must not contain the PDF.
    - scale (float): render scale; 2.0 is ~144 DPI, legible for dense policy tables.
    Outputs:
    - dict: manifest {source_pdf, page_count, pages: [{page, text_file, image_file, char_count, low_text}], low_text_pages}.
    Typical response: {"page_count": 3, "low_text_pages": [], ...}.
    """

    pdf_path = pdf_path.expanduser().resolve()
    output_dir = output_dir.expanduser().resolve()
    if not pdf_path.is_file():
        raise PdfPagesError(f"Input file not found: {pdf_path}")
    if pdf_path.suffix.lower() != ".pdf":
        raise PdfPagesError("Input must be a .pdf file.")
    if pdf_path.parent == output_dir:
        raise PdfPagesError("Output directory must not be the PDF's own directory; use a dedicated working directory.")
    if scale <= 0:
        raise PdfPagesError("Scale must be positive.")

    pdfium = _require("pypdfium2", "pypdfium2")
    _require("PIL", "Pillow")
    try:
        document = pdfium.PdfDocument(str(pdf_path))
    except pdfium.PdfiumError as error:
        raise PdfPagesError(f"Cannot open PDF (corrupt or password-protected?): {error}") from error

    output_dir.mkdir(parents=True, exist_ok=True)
    pages: list[dict[str, Any]] = []
    try:
        for index in range(len(document)):
            number = index + 1
            page = document[index]
            try:
                textpage = page.get_textpage()
                text = textpage.get_text_range().replace("\r\n", "\n").replace("\r", "\n")
                textpage.close()
                image = page.render(scale=scale).to_pil()
            finally:
                page.close()

            text_file = output_dir / f"page-{number:03d}.txt"
            image_file = output_dir / f"page-{number:03d}.png"
            text_file.write_text(text, encoding="utf-8")
            image.save(image_file)
            char_count = len(text.strip())
            pages.append(
                {
                    "page": number,
                    "text_file": text_file.name,
                    "image_file": image_file.name,
                    "char_count": char_count,
                    "low_text": char_count < LOW_TEXT_CHARS,
                }
            )
    finally:
        document.close()

    manifest = {
        "source_pdf": pdf_path.name,
        "page_count": len(pages),
        "pages": pages,
        "low_text_pages": [page["page"] for page in pages if page["low_text"]],
    }
    (output_dir / "pages.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pdf_pages", description="Dump each PDF page as text and a PNG image")
    parser.add_argument("--pdf", required=True, type=Path, help="Path to the source .pdf file")
    parser.add_argument("--output-dir", required=True, type=Path, help="Working directory for page-NNN.txt/.png and pages.json")
    parser.add_argument("--scale", type=float, default=2.0, help="Render scale (default 2.0, about 144 DPI)")
    args = parser.parse_args(argv)
    try:
        manifest = dump_pages(args.pdf, args.output_dir, args.scale)
    except (PdfPagesError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {manifest['page_count']} pages to {args.output_dir.expanduser().resolve()}")
    if manifest["low_text_pages"]:
        print(f"Low-text (likely scanned) pages, transcribe from the image: {manifest['low_text_pages']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
