"""Tests for the policy2graph_enhanced pdf_pages helper."""

import importlib.util
import json
from pathlib import Path

import pytest

_MODULE_PATH = Path(__file__).resolve().parent.parent / "policy2graph_enhanced" / "scripts" / "pdf_pages.py"
_spec = importlib.util.spec_from_file_location("pdf_pages", _MODULE_PATH)
assert _spec and _spec.loader
pdf_pages = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pdf_pages)


def _write_pdf(path: Path, page_texts: list[str]) -> Path:
    """Write a minimal Helvetica PDF with one text line per page ("" = no text layer)."""

    page_ids = [3 + 2 * i for i in range(len(page_texts))]
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % pid for pid in page_ids) + b"] /Count %d >>" % len(page_ids),
    ]
    for pid, text in zip(page_ids, page_texts):
        stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET".encode() if text else b""
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
            b"/Resources << /Font << /F1 << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> >> >> >>" % (pid + 1)
        )
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    path.write_bytes(bytes(out))
    return path


def test_dump_pages_writes_text_images_and_flags_low_text_pages(tmp_path: Path) -> None:
    """Each page gets a .txt and a readable .png; pages without a text layer are flagged."""

    pytest.importorskip("pypdfium2")
    image_module = pytest.importorskip("PIL.Image")
    pdf = _write_pdf(tmp_path / "policy.pdf", ["Applicants must provide a recent paystub.", ""])
    original = pdf.read_bytes()
    work = tmp_path / "work" / "pages"

    assert pdf_pages.main(["--pdf", str(pdf), "--output-dir", str(work), "--scale", "1"]) == 0

    manifest = json.loads((work / "pages.json").read_text(encoding="utf-8"))
    assert manifest["page_count"] == 2
    assert manifest["low_text_pages"] == [2]
    assert "Applicants must provide a recent paystub." in (work / "page-001.txt").read_text(encoding="utf-8")
    with image_module.open(work / "page-001.png") as image:
        assert image.size == (612, 792)
    assert (work / "page-002.png").is_file()
    assert pdf.read_bytes() == original


@pytest.mark.parametrize(
    ("name", "content", "output", "message"),
    [
        ("policy.docx", b"x", "work", "must be a .pdf"),
        ("policy.pdf", b"not a pdf", "work", "Cannot open PDF"),
        ("policy.pdf", b"%PDF-1.4", ".", "PDF's own directory"),
    ],
)
def test_dump_pages_rejects_bad_inputs(tmp_path: Path, name: str, content: bytes, output: str, message: str) -> None:
    """Non-PDF inputs, unreadable PDFs, and writing next to the source are rejected."""

    pytest.importorskip("pypdfium2")
    source = tmp_path / name
    source.write_bytes(content)

    with pytest.raises(pdf_pages.PdfPagesError, match=message):
        pdf_pages.dump_pages(source, tmp_path / output)
