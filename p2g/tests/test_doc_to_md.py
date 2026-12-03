"""Tests for the policy2graph_enhanced doc_to_md conversion step."""

import importlib.util
from pathlib import Path

import pytest

_MODULE_PATH = Path(__file__).resolve().parent.parent / "policy2graph_enhanced" / "scripts" / "doc_to_md.py"
_spec = importlib.util.spec_from_file_location("doc_to_md", _MODULE_PATH)
assert _spec and _spec.loader
doc_to_md = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(doc_to_md)


def test_html_converts_to_policy_md_without_embedded_images(tmp_path: Path) -> None:
    """HTML headings and lists become Markdown; base64 images are dropped; output dirs are created."""

    pytest.importorskip("bs4")
    pytest.importorskip("markdownify")
    source = tmp_path / "policy.html"
    source.write_text(
        "<html><body><h1>Payroll Policy</h1><p>Intro</p><p></p><p></p>"
        '<ol><li>Check paystub</li></ol><img src="data:image/png;base64,AAAA"></body></html>',
        encoding="utf-8",
    )
    output = tmp_path / "out" / "policy.md"

    assert doc_to_md.main(["--input", str(source), "--output", str(output)]) == 0

    markdown = output.read_text(encoding="utf-8")
    assert markdown.startswith("# Payroll Policy\n")
    assert "1. Check paystub" in markdown
    assert "data:image" not in markdown
    assert "\n\n\n" not in markdown
    assert source.read_text(encoding="utf-8").startswith("<html>")


@pytest.mark.parametrize(
    ("name", "output_name", "message"),
    [
        ("policy.doc", "policy.md", "saved as a .docx"),
        ("policy.pdf", "policy.md", "PDF is transcribed"),
        ("policy.rtf", "policy.md", "must be a .docx"),
        ("policy.html", "policy.txt", ".md extension"),
        ("policy.md", "policy.md", "Refusing to overwrite"),
    ],
)
def test_convert_rejects_unsafe_or_unsupported_paths(tmp_path: Path, name: str, output_name: str, message: str) -> None:
    """Legacy Word, unsupported formats, non-.md outputs, and in-place overwrites are rejected."""

    source = tmp_path / name
    source.write_text("# Policy\n", encoding="utf-8")

    with pytest.raises(doc_to_md.ConversionError, match=message):
        doc_to_md.convert(source, tmp_path / output_name)
