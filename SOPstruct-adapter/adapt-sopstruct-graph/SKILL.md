---
name: adapt-sopstruct-graph
description: Convert a legacy SOPStruct JSON DAG into the current policy graph schema using the original policy Markdown as the authoritative source. Use when adapting SOPStruct outputs containing sop_metadata, segments, structured_sop, and edges into the repository's schema/graph.schema.json contract while preserving traceability, correcting source conflicts, and reporting removals or structural changes.
---

# Adapt SOPStruct Graph

Convert an unchanged legacy SOPStruct graph into a source-grounded current-schema graph. Treat the policy as authoritative and the legacy graph as a structural proposal.

## Workflow

1. Run the preparation script:

   ```powershell
   .\.venv\Scripts\python.exe SOPstruct-adapter\adapt-sopstruct-graph\scripts\adapter.py prepare --policy <policy.md> --legacy <graph.json> --output <context.json>
   ```

2. Read the complete policy text and legacy segment catalog in the generated context. Interpret policy metadata, structure, and meaning semantically; do not assume YAML front matter or Markdown heading conventions. Resolve every preparation diagnostic before continuing.
3. Read these prompt resources in order:
   - `references/01-reconcile.md`
   - `references/02-adapt-nodes.md`
   - `references/03-adapt-routing.md`
4. Produce an adaptation plan that validates against `references/adaptation-plan.schema.json`.
5. Read `references/05-adapt-memory.md` and author a separate reviewed Markdown memory template.
6. Run the compiler:

   ```powershell
   .\.venv\Scripts\python.exe SOPstruct-adapter\adapt-sopstruct-graph\scripts\adapter.py compile --context <context.json> --plan <adaptation-plan.json> --memory <memory-template.md> --report-output <conversion-report.json> --model <model> --reasoning-effort <effort>
   ```

   The compiler writes the execution inputs to `SOPstruct-adapter/adapted-input/` using the fixed names `policy.md`, `graph.json`, `overlay.json`, and `memory.md`.
7. After every successful compilation, read `graph_metadata.graph_id` from the generated `graph.json` and write that exact value into the Graph ID field in the generated `memory.md`.
8. If compilation fails, inspect the conversion report. Repair only the reported plan fields.
9. Read `references/04-review.md` and review the compiled graph and memory template against the policy.
10. Recompile after any review correction, then repeat the Graph ID update. Deliver `SOPstruct-adapter/adapted-input/` and the conversion report.

## Non-negotiable rules

- Never modify or overwrite the policy or legacy graph.
- Never treat legacy validation scores as proof of policy fidelity.
- Preserve legacy node IDs and topology when the current contract permits it.
- Change topology only when required by the current schema or directly supported by the policy.
- Account for every legacy node exactly: map it to one or more target nodes, or list it under `removed_nodes`.
- Preserve legacy segments as non-executable graph groupings.
- Keep each legacy `static_prompt` verbatim as node guidance in the generated overlay; do not fold it into the graph prompt.
- Author predefined memory variables directly in Markdown and exclude document metadata, legacy accumulators, node outcomes, and audit records.
- Assign every target node to the exact SOPStruct `segment_id` containing its mapped legacy source node.
- Use segment IDs, not parsed headings or invented locators, for policy grounding.
- Do not invent policy, knowledge, or skill references.
- Record every source correction, removal, split, merge, and material routing change.
- Keep metadata and control defaults explicit in the adaptation plan.
- Stop with `needs_review` when the policy and legacy graph do not support a safe conversion.

## Resources

- `scripts/adapter.py` prepares source context and compiles and validates reviewed plans.
- `references/adaptation-plan.schema.json` defines the semantic plan contract.
- `references/01-reconcile.md` reconciles legacy content with the policy.
- `references/02-adapt-nodes.md` defines node conversion.
- `references/03-adapt-routing.md` defines conservative routing conversion.
- `references/04-review.md` defines the final fidelity review.
- `references/05-adapt-memory.md` defines policy-derived predefined memory variables.
