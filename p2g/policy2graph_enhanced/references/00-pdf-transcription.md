# 00 — PDF Transcription

> Step 0 for PDF policies. Adapted from the `pdf_to_policy_md` skill. Read this only when the source policy is a `.pdf`; `.docx`/`.html` sources use `scripts/doc_to_md.py`, and Markdown needs no conversion.

PDF has no reliable heading, list, or table structure, so a PDF is **transcribed** by the agent, not converted by a library. The deterministic helpers below make the PDF readable and keep hyperlinks faithful. The resulting `<output_root>/policy.md` becomes the authoritative policy input for `prepare`.

## Tools

Run from this skill directory with the p2g venv (`../.venv/bin/python`). Use a temporary working directory `<work>` outside `<output_root>`; nothing in it is delivered.

```bash
# Per-page text layer (page-NNN.txt), rendered page image (page-NNN.png), and pages.json.
../.venv/bin/python scripts/pdf_pages.py --pdf <policy.pdf> --output-dir <work>/pages

# Every link: page, anchor text, raw URI, normalized URI, cleaning issues.
../.venv/bin/python scripts/pdf_links.py extract --pdf <policy.pdf> --output <work>/links.json

# Verify the Markdown carries exactly the PDF's link targets (exit 1 on failure).
../.venv/bin/python scripts/pdf_links.py check --pdf <policy.pdf> --markdown <output_root>/policy.md
```

- An agent cannot read a `.pdf` file directly (viewing it returns compressed bytes), so always read the PDF through `pdf_pages.py` output: the `.txt` files for exact wording and the `.png` images for structure.
- `pages.json` lists `low_text_pages`: pages with almost no text layer, usually scanned. Transcribe those from the image alone and flag them in the report.
- `pdf_links.py --backend auto` (default) uses macOS PDFKit through `osascript`, which provides page and anchor text. Elsewhere it uses `scan`, which finds URIs in the raw PDF but has no page or anchor text; place those links by matching the URI to the visible text.
- `pdf_links.py` normalizes two known kinds of malformed source URI and reports each one: `concatenated_uri` (a second `http(s):/` run into the first; the first is kept) and `trailing_characters` (digits after a file extension, such as `.jpg6`).

## Workflow

1. Run `pdf_pages.py`. Read every page: the text file for exact wording and the image for real structure. Text extraction flattens tables, drops emphasis, and can misorder columns; the image shows the real layout.
2. Run `pdf_links.py extract` and read the link list before writing anything.
3. Write `<output_root>/policy.md` following the transcription rules below. Ask before overwriting an existing file, and never write over the source PDF.
4. Add each link inline on the text it belongs to, using the normalized URI. Where the same anchor text links to different targets in different places, keep each occurrence's own target.
5. Run `pdf_links.py check`. Fix every `missing_from_markdown` and `not_in_pdf` entry. Explain every `count_differences` entry; a link split across a line or page break is the usual cause.
6. Continue with workflow step 1 (`prepare`) using `<output_root>/policy.md`. Review the derived `policy_id` and check that `diagnostics.repeated_headings` is empty or intended.
7. Delete `<work>`. In the final report, state what was transcribed, every normalized URI, every count difference, every low-text page, and any content you could not read reliably.

## Transcription rules

- **Preserve wording.** Copy source text exactly, including typos, inconsistent terms, and repeated passages. Do not summarize, merge near-duplicate sections, or correct the policy.
- **Preserve every item.** Every requirement, note, condition, exception, footnote, and reference must appear once in source order. Repeated blocks (for example, the same document checks under two options) stay repeated, so each one carries its own differences.
- **Use structure, not layout.** One `#` title. Use `##` for major sections and numbered steps, `###` and `####` for sub-sections such as primary and secondary documents. Make every heading unique, for example by numbering (`1.2.2 T4`, `2.2.2 T4`), so segmentation does not report repeated headings.
- **Checks as numbered lists.** Turn rows of a checklist table into numbered items. Keep notes with the item they qualify. Keep the source's bold and italic emphasis.
- **Side columns as annotations.** Keep per-row reference columns (for example, system screen and field) as an italic line under the item they belong to, naming the source column headers.
- **Tables only when they are tables.** Use a Markdown table for genuine comparison matrices; use `<br>` for lists inside cells.
- **Header note.** Start with a short blockquote naming the source PDF and page count, how side columns are represented, and every normalized link.
- **Drop page furniture.** Omit running headers, footers, and page numbers that repeat on every page; keep anything that carries policy content.
- **Do not invent.** Add no version, date, owner, or metadata the PDF does not state. If text is illegible or ambiguous, keep your best reading and flag it in the report rather than guessing silently.
- **Links stay inline.** Do not move links into a reference list; segmentation copies text by section, and an inline link stays attached to the requirement it supports.

## Limits

- Transcription is agent work, not deterministic conversion. A person should compare the Markdown against the PDF before it is treated as authoritative.
- Only URI link annotations are extracted. Internal jump links (page destinations) are rendered as Markdown anchors where useful and are not checked.
- Scanned (image-only) PDFs have no text layer; transcription then relies entirely on page images and needs closer review.
- Password-protected or corrupt PDFs fail in `pdf_pages.py`; stop with `needs_review` and ask for an unlocked copy.
