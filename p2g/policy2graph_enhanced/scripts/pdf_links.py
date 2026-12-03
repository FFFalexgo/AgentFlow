"""Extract hyperlinks from a policy PDF and check them against a Markdown transcription.

Standard library only. On macOS, PDFKit (through ``osascript``) supplies each
link's page and anchor text; elsewhere a raw PDF scan supplies URIs only.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
import zlib
from collections import Counter
from pathlib import Path

_JXA_SCRIPT = r"""
ObjC.import('PDFKit');
function run(argv) {
  var doc = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]));
  if (doc.isNil()) { throw new Error('Cannot open PDF: ' + argv[0]); }
  var out = [];
  for (var i = 0; i < doc.pageCount; i++) {
    var page = doc.pageAtIndex(i);
    var anns = page.annotations;
    for (var j = 0; j < anns.count; j++) {
      var a = anns.objectAtIndex(j);
      if (a.type.js !== 'Link') continue;
      var b = a.bounds;
      var sel = page.selectionForRect($.NSMakeRect(b.origin.x - 1, b.origin.y - 1, b.size.width + 2, b.size.height + 2));
      out.push({
        page: i + 1,
        y: Math.round(b.origin.y),
        anchor: sel.isNil() ? '' : sel.string.js.replace(/\s+/g, ' ').trim(),
        uri: a.URL.isNil() ? null : a.URL.absoluteString.js
      });
    }
  }
  return JSON.stringify(out);
}
"""

_URI_LITERAL = re.compile(rb"/URI\s*\(((?:\\.|[^\\)])*)\)", re.S)
_URI_HEX = re.compile(rb"/URI\s*<([0-9A-Fa-f\s]+)>")
_STREAM = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)
_EMBEDDED_SCHEME = re.compile(r"(?<=.)https?:/")
_TRAILING_DIGITS = re.compile(r"(\.(?:pdf|jpe?g|png|gif|aspx|html?|docx?|xlsx?|pptx?))\d+$", re.I)
_MD_LINK = re.compile(r"\]\(<?(https?://[^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")
_MD_AUTOLINK = re.compile(r"<(https?://[^>\s]+)>")


def normalize_uri(uri: str) -> tuple[str, list[str]]:
    """Return the cleaned URI and the names of the cleaning rules applied."""
    issues = []
    embedded = _EMBEDDED_SCHEME.search(uri)
    if embedded:
        uri = uri[: embedded.start()]
        issues.append("concatenated_uri")
    cleaned = _TRAILING_DIGITS.sub(r"\1", uri)
    if cleaned != uri:
        uri = cleaned
        issues.append("trailing_characters")
    return uri, issues


def _unescape_pdf_string(raw: bytes) -> bytes:
    return re.sub(rb"\\([()\\])", rb"\1", raw)


def scan_uris(pdf_bytes: bytes) -> list[str]:
    """Find every /URI action in the raw PDF and its Flate-compressed streams."""
    chunks = [pdf_bytes]
    for match in _STREAM.finditer(pdf_bytes):
        try:
            chunks.append(zlib.decompress(match.group(1)))
        except zlib.error:
            continue
    uris = []
    for chunk in chunks:
        uris += [_unescape_pdf_string(m.group(1)).decode("latin-1") for m in _URI_LITERAL.finditer(chunk)]
        uris += [
            bytes.fromhex(re.sub(rb"\s", b"", m.group(1)).decode()).decode("latin-1")
            for m in _URI_HEX.finditer(chunk)
        ]
    return uris


def _pdfkit_links(pdf: Path) -> list[dict[str, object]]:
    result = subprocess.run(
        ["osascript", "-l", "JavaScript", "-e", _JXA_SCRIPT, str(pdf.resolve())],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)


def extract_links(pdf: Path, backend: str = "auto") -> dict[str, object]:
    """Return link records for ``pdf`` with normalized URIs and any cleaning issues."""
    if backend == "auto":
        backend = "pdfkit" if sys.platform == "darwin" and shutil.which("osascript") else "scan"
    if backend == "pdfkit":
        raw = _pdfkit_links(pdf)
    else:
        raw = [{"page": None, "y": None, "anchor": None, "uri": uri} for uri in scan_uris(pdf.read_bytes())]

    links = []
    for record in raw:
        uri = record["uri"]
        normalized, issues = normalize_uri(uri) if uri else (None, [])
        links.append({**record, "normalized_uri": normalized, "issues": issues})
    return {"source_pdf": pdf.name, "backend": backend, "links": links}


def markdown_uris(markdown: str) -> list[str]:
    inline = _MD_LINK.findall(markdown)
    return inline + _MD_AUTOLINK.findall(_MD_LINK.sub("", markdown))


def check_markdown(links: list[dict[str, object]], markdown: str) -> dict[str, object]:
    """Compare PDF link targets with Markdown link targets.

    Missing or extra targets fail the check. Per-target count differences are
    warnings because one PDF link can be split into several annotations (for
    example across a page break).
    """
    pdf_counts = Counter(link["normalized_uri"] for link in links if link["normalized_uri"])
    md_counts = Counter(markdown_uris(markdown))
    missing = sorted(set(pdf_counts) - set(md_counts))
    extra = sorted(set(md_counts) - set(pdf_counts))
    count_differences = {
        uri: {"pdf": pdf_counts[uri], "markdown": md_counts[uri]}
        for uri in sorted(set(pdf_counts) & set(md_counts))
        if pdf_counts[uri] != md_counts[uri]
    }
    return {
        "ok": not missing and not extra,
        "pdf_link_count": sum(pdf_counts.values()),
        "markdown_link_count": sum(md_counts.values()),
        "missing_from_markdown": missing,
        "not_in_pdf": extra,
        "count_differences": count_differences,
        "normalized": [
            {"page": link["page"], "anchor": link["anchor"], "uri": link["uri"], "issues": link["issues"]}
            for link in links
            if link["issues"]
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    extract = sub.add_parser("extract", help="List every link in the PDF as JSON.")
    check = sub.add_parser("check", help="Check that a Markdown transcription carries every PDF link target.")
    for cmd in (extract, check):
        cmd.add_argument("--pdf", type=Path, required=True)
        cmd.add_argument("--backend", choices=["auto", "pdfkit", "scan"], default="auto")
    extract.add_argument("--output", type=Path, help="Write JSON here instead of stdout.")
    check.add_argument("--markdown", type=Path, required=True)
    args = parser.parse_args(argv)

    extracted = extract_links(args.pdf, args.backend)
    if args.command == "extract":
        text = json.dumps(extracted, indent=2, ensure_ascii=False)
        if args.output:
            args.output.write_text(text + "\n", encoding="utf-8")
        else:
            print(text)
        return 0

    report = check_markdown(extracted["links"], args.markdown.read_text(encoding="utf-8"))
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
