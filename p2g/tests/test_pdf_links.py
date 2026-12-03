"""Tests for PDF link extraction and Markdown link checking."""

import importlib.util
import zlib
from pathlib import Path

_MODULE_PATH = Path(__file__).resolve().parent.parent / "policy2graph_enhanced" / "scripts" / "pdf_links.py"
_spec = importlib.util.spec_from_file_location("pdf_links", _MODULE_PATH)
assert _spec and _spec.loader
pdf_links = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pdf_links)

DOC = "https://example.com/policies/000-5105.pdf"
IMG = "https://example.com/images/customer%20information.jpg"


def test_normalize_uri_repairs_known_source_defects() -> None:
    assert pdf_links.normalize_uri(DOC + "https:/example.com/images/x.jpg") == (DOC, ["concatenated_uri"])
    assert pdf_links.normalize_uri(IMG + "6") == (IMG, ["trailing_characters"])
    assert pdf_links.normalize_uri("https://example.com/a.html") == ("https://example.com/a.html", [])


def test_scan_finds_plain_escaped_hex_and_compressed_uris() -> None:
    compressed = zlib.compress(b"<< /S /URI /URI (" + IMG.encode() + b"6) >>")
    pdf = (
        b"%PDF-1.7\n1 0 obj << /S /URI /URI (https://example.com/a\\(1\\).pdf) >> endobj\n"
        b"2 0 obj << /S /URI /URI <" + DOC.encode().hex().encode() + b"> >> endobj\n"
        b"3 0 obj << /Filter /FlateDecode >>\nstream\n" + compressed + b"\nendstream\nendobj\n"
    )
    assert pdf_links.scan_uris(pdf) == ["https://example.com/a(1).pdf", DOC, IMG + "6"]


def test_check_fails_on_missing_or_extra_targets_and_warns_on_counts() -> None:
    links = [
        {"page": 1, "anchor": "Name Mismatch", "uri": DOC, "normalized_uri": DOC, "issues": []},
        {"page": 2, "anchor": "Name Mismatch", "uri": DOC, "normalized_uri": DOC, "issues": []},
        {"page": 3, "anchor": "Customer Information", "uri": IMG + "6", "normalized_uri": IMG, "issues": ["trailing_characters"]},
    ]

    good = pdf_links.check_markdown(links, f"[Name Mismatch]({DOC}) and [Customer Information](<{IMG}>)")
    assert good["ok"]
    assert good["count_differences"] == {DOC: {"pdf": 2, "markdown": 1}}
    assert [n["issues"] for n in good["normalized"]] == [["trailing_characters"]]

    bad = pdf_links.check_markdown(links, f"[Name Mismatch]({DOC}) and <https://example.com/other.pdf>")
    assert not bad["ok"]
    assert bad["missing_from_markdown"] == [IMG]
    assert bad["not_in_pdf"] == ["https://example.com/other.pdf"]
