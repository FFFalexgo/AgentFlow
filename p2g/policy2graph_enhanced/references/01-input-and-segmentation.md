# 01 — Input and Segmentation

> Detailed segmentation rules for the authoring workflow. This resource implements §4.1 and §4.5 of the plan. Read it after running `prepare` and before decomposition (`02`).

## Input

If the source policy is a Word (`.docx`) or HTML document, convert it first with `scripts/doc_to_md.py` (workflow step 0) and pass the resulting `policy.md` to `prepare`. If it is a PDF, transcribe it first by following `00-pdf-transcription.md`. Conversion and transcription keep document text faithfully, but table layout, nested lists, and heading levels can be lost. Before segmenting, compare the Markdown with the original document wherever structure matters. Record any conversion loss as a review note rather than rewriting the source.

Run `prepare` first, then read the generated `artifacts/prepare-context.json`. It provides:

- `metadata` — the resolved `policy_id`, `graph_id`, `graph_version`, title, version, and `source_uri`, plus `identity_source` (`explicit`, `title`, or `filename`). If `identity_source` is `filename`, surface the proposed id for review rather than treating it as authoritative.
- `policy_text` — the complete, unchanged source. Segment from this, never from a summary.
- `outline` — a best-effort list of Markdown headings with line numbers. It is a **hint only**; it may be empty or misleading for unstructured policies. Never treat it as authoritative boundaries.
- `diagnostics.repeated_headings` — headings that occur more than once. When you cite one as a boundary, disambiguate it by its line number so the wrong occurrence is not selected.

## Boundary proposal

1. Read the complete policy before proposing any boundary.
2. Detect boundaries from meaning, not just headings: process phases, numbered steps, actor or system changes, decision-table boundaries, preconditions, cross-cutting rules, and terminal outcomes.
3. A segment is a coherent sub-workflow that can be decomposed on its own.

## Extraction

After boundaries are chosen, return the exact source text for each accepted boundary in the segment record. Deterministic programmatic extraction from heading strings is not reliable for unstructured policies and is not performed by the compiler — you return the text. When a boundary marker repeats, record a line-disambiguated locator so the region is unambiguous.

## Segment records

Each segment in the authoring plan carries:

- `segment_id` — a stable identifier such as `segment_1`, independent of heading text.
- `title` — a reader-facing title.
- `locator` — `{ "start": ..., "end": ... }` heading references or approximate positions so a reviewer can find the region. No content hash is required.
- `text` — the exact source text of the segment.

## Size guidance

Semantic density is the rule; the numbers are soft guardrails, not hard limits:

- Aim for roughly 3–8 coherent segments for a typical policy.
- Aim for a handful of nodes per segment; split a segment that would otherwise exceed about 8–10 nodes or mix unrelated sub-workflows.
- Keep a very short policy as a single segment.

## Descriptive segments and coverage

- Preserve descriptive segments for traceability even when they produce no node; their content is carried into `memory.json` variables or node prompts during decomposition, not lost.
- Every executable node authored later must belong to exactly one origin segment.
