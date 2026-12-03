---
name: policy2graph_enhanced
description: Generate a detailed current-schema executable policy graph package directly from one authoritative policy or SOP document (Markdown, or Word .docx / HTML / PDF converted to policy.md first), with every node tied to its registered source policy blocks. Use when asked to turn a policy, SOP, or procedure document into an executor graph, a graph.json package, or "policy2graph" output. The skill registers the policy as atomic blocks, segments the policy, expands each independent route-changing rule into a source-grounded decision and focused branch actions, cites the exact policy blocks each node implements, and compiles directly to the executor contract.
---

# policy2graph — Policy to Executor Graph

Generate a current-schema executable policy graph package directly from one authoritative policy or SOP. The skill registers the policy as atomic source blocks, segments the policy, decomposes each segment into source-grounded nodes, authors executor-native routing and memory, records the registered blocks behind every node as `policy_refs[].block_refs`, and compiles directly to the executor package.

## Inputs

- One policy or SOP document path: UTF-8 Markdown (`.md`), Word (`.docx`), HTML (`.html`/`.htm`), or PDF (`.pdf`). Non-Markdown documents become `policy.md` in step 0. The content may be unorganized text with no reliable metadata.
- Optional: an output root (defaults to `./<policy_id>`), a `policy_id`/`graph_id` (derived from the policy title or file name when absent), and approved knowledge references.

## Output

An executor-loadable package plus non-runtime audit artifacts.

```text
<output_root>/policy.md     # converted/transcribed source policy (step 0; only for .docx/.html/.pdf input)
<output_root>/package/
├── graph.json          # validates against schema/graph.schema.json and validate_graph(); every policy_refs entry has block_refs
├── memory.json           # one <execution_id> placeholder, graph id, predefined variables
├── overlay.json        # empty human-owned skeleton (guidance and skills to be filled by a human)
└── policy.md           # preserved source policy
<output_root>/artifacts/
├── prepare-context.json
├── block-registration/
│   ├── policy.md               # byte-for-byte copy of the registered policy
│   ├── block-registry.json     # authoritative block text, line locators, and hashes (PB-0001, ...)
│   └── registration-report.md
├── authoring-plan.json
├── generation-report.json
└── graph-review.md
```

The executor never reads the audit artifacts; keep them outside `package/`. The visualization resolves each `block_refs` ID against `block-registry.json`, which stays the only source of block text, locators, and hashes.

## Environment

`p2g/` is its own Poetry project with an in-project `p2g/.venv`. Before step 0, run `poetry install --extras dev` from `p2g/` if `p2g/.venv` is missing. Commands below run from this skill directory and call each venv's interpreter explicitly; a bare `python` resolves to the system interpreter, which lacks the converter packages. `../.venv/bin/python` (p2g venv) runs `doc_to_md.py`, `pdf_pages.py`, `pdf_links.py`, `prepare`, `register_blocks.py`, `label_node_blocks.py`, and `render-review`. `compile` and `validate` import the executor from `service/agentflow-agentcore-runtime`, so they use `../../service/.venv/bin/python` (`poetry install` in `service/`). `compile` also loads `scripts/label_node_blocks.py` to check block references.

## Workflow

0. Convert to `<output_root>/policy.md` (skip when the input is already Markdown). Use this `policy.md` as `--policy` in every later step.
   - `.docx`/`.html`/`.htm`: `../.venv/bin/python scripts/doc_to_md.py --input <policy.docx|policy.html> --output <output_root>/policy.md`. Converts the document to UTF-8 Markdown (via mammoth → HTML → markdownify), keeping headings, lists, and tables and dropping embedded images. It never modifies the source document. Confirm it exits `0` and prints `Wrote Markdown: <path>`. Then open the Markdown and check that headings, numbered steps, and tables came through intact before going on. Legacy `.doc`/`.docm` files must first be saved as `.docx`.
   - `.pdf`: follow `references/00-pdf-transcription.md`. `scripts/pdf_pages.py` dumps each page's text and a PNG image so the agent can read the PDF; the agent transcribes it into `policy.md` under the faithful-transcription rules; `scripts/pdf_links.py` extracts the PDF's hyperlinks and checks that the Markdown carries every one.
   - Any other format: stop with `needs_review` and ask for a `.docx`, `.html`, `.pdf`, or `.md` version.
1. Prepare: `../.venv/bin/python scripts/policy_graph.py prepare --policy <policy.md> [--output-root <dir>] [--policy-id <id>]`. Reads the policy without changing it, derives metadata, and records reviewed segment boundaries and text.
2. Read the reference resources in order:
   - `references/01-input-and-segmentation.md`
   - `references/02-semantic-decomposition.md`
   - `references/03-executor-node-lowering.md`
   - `references/04-routing-and-memory.md`
   - `references/05-validation-and-review.md`
   - `references/06-policy-blocks-and-node-references.md`
3. Register policy blocks (`06` Part A). Write a temporary registration plan **outside** `<output_root>`, one step per block, with `policy_id`, `source_uri`, and `version` matching the prepare context and the plan's policy source. Then run `../.venv/bin/python scripts/register_blocks.py --policy <policy.md> --plan <tmp>/registration-plan.json --output-root <output_root>/artifacts/block-registration`. Continue only when it exits `0` and `registration-report.md` says `ready`.
4. Author a semantic plan that validates against `references/authoring-plan.schema.json`. Perform the mandatory decision-first decomposition pass in `02`: enumerate every condition, exception, applicability rule, type choice, result choice, and destination rule before consolidating actions. After writing the node prompts, give every `policy_refs` entry `block_refs`: the smallest justified set of registered blocks that the node's prompt and result requirement implement (`06` Part B).
5. Compile: `../../service/.venv/bin/python scripts/policy_graph.py compile --context <context.json> --plan <plan.json> --block-registry <output_root>/artifacts/block-registration/block-registry.json`. Deterministically validates the `block_refs` against the registry and compiles the reviewed plan into the package (including `memory.json` from the plan's memory variables). Review `block_registry.unreferenced_task_blocks` in `generation-report.json`.
6. Validate: `../../service/.venv/bin/python scripts/policy_graph.py validate --package <output_root>/package` runs JSON Schema, `executor.validation.validate_graph()`, and `PolicyGraph.load()`.
7. Review: `../.venv/bin/python scripts/policy_graph.py render-review ...` renders the Mermaid route view and the node (with block references), Decide-branch, and memory-variable catalogs.

## Non-negotiable rules

- Never modify or overwrite the source policy, and never write outputs over an input path.
- Use only the three executor categories: `observe`, `process`, `decide`. Observe covers human-input requests; there is no separate human-input category.
- Extract source rules atomically. A source item must not hide multiple independently applicable conditions, actions, exceptions, or outcomes merely because they appear in one paragraph or numbered step.
- Do not hide a route-changing rule inside an Observe or Process prompt. Create a Decide for each independent source-supported applicability, exception, type, authority, result, or destination gate when its outcomes select different successors or terminate a path. Combine gates only when they use the same evidence and have the same branch map.
- Keep branch actions focused. A Process may perform several field checks on one object when they always execute together, but it must not combine independently optional document families, scenarios, or downstream routes. Use forward-only branch-and-rejoin chains to serialize applicable reviews.
- Author self-contained node prompts. Policy references are provenance, not a substitute for prompt content. Node agents have no runtime access to the source policy.
- Register every source line in exactly one block, with one step per block, and never rewrite the source text. Every `policy_refs` entry cites `block_refs` that include at least one task block. Each cited block is justified by specific text in the node's prompt or result requirement, and the IDs are listed in registry source order. Never cite sibling blocks just because they share a section, and never label a compiled package after the fact.
- Every Decide node has at least two outcome keys, and at least two outcomes must route differently (a different successor or a terminal path). A single-outcome unit, or a pass/fail check whose outcomes all continue to the same successor, is a Process node that records the valid/invalid finding — not a Decide.
- `decision` is a Decide-only routing selector, not a validity flag; Observe and Process result requirements record findings in the `summary` (optionally `reason_codes`) and must never ask for a `decision`. The runtime rejects an Observe or Process result that sets one.
- Entry nodes define independent paths that execute sequentially in declared order and must not converge. Every `next` (top-level or per-branch) holds zero or one node id, and a terminal path is an empty `next`. Fan-out is rejected by the runtime.
- Distinct predecessors within one entry path may converge on one node as an OR-merge. With no fan-out, only the selected branch reaches the merge. Resolve genuine fan-out by absorbing, serializing, or per-branch duplication when policy-faithful; otherwise stop with `needs_review`.
- Descriptive content that later nodes need goes into `memory.json` as predefined variables, selected by cross-node consumption, not by importance. Discrete case values an observe node captures for two or more later nodes are promoted to `runtime` variables (blank value, scoped by execution/document/subject); policy-defined constants become `static` variables. Do not flood `memory.json` with policy prose.
- Emit `overlay.json` only as an empty human-owned skeleton; never invent overlay guidance or skill bindings.
- Set `lifecycle_status` to `generated`; never mark output `reviewed` or `approved`.
- Leave `knowledge_refs` and `skills` empty unless approved, resolvable references are supplied.

## Stopping conditions

Stop with `needs_review` when the policy contains unsupported cycles, requires genuine concurrency, has ambiguous source authority or identity, or lacks metadata that cannot be safely derived. Also stop when block registration cannot be `ready` or a node cannot be tied to a task block (see the review conditions in `06`).

## Resources

- `scripts/doc_to_md.py` — deterministic `.docx`/`.html` → `policy.md` conversion (step 0).
- `scripts/pdf_pages.py` — per-page text and PNG images of a PDF for transcription (step 0, PDF).
- `scripts/pdf_links.py` — PDF hyperlink `extract` and Markdown link `check` (step 0, PDF).
- `references/00-pdf-transcription.md` — PDF transcription workflow and rules (step 0, PDF only).
- `scripts/policy_graph.py` — deterministic `prepare`, `compile` (with `--block-registry`), `validate`, and `render-review` commands.
- `scripts/register_blocks.py` — deterministic block registry build (step 3).
- `scripts/label_node_blocks.py` — block-reference checks that `compile --block-registry` uses. It can also run alone to label a graph that has no overlay.
- `references/06-policy-blocks-and-node-references.md` — block registration, node `block_refs` selection, and compile-time block checks.
- `references/authoring-plan.schema.json` — closed contract for the semantic authoring plan.
- `references/01-input-and-segmentation.md` — input preflight, boundary proposal, and segmentation.
- `references/02-semantic-decomposition.md` — source-item coverage, direct node classification, and completeness.
- `references/03-executor-node-lowering.md` — the three categories, prompts, and result requirements.
- `references/04-routing-and-memory.md` — topology restrictions, outcomes, terminals, and memory ownership.
- `references/05-validation-and-review.md` — deterministic checks, semantic review, and the delivery gate.
