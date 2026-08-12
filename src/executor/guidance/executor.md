# Runtime Agent Instructions

## Node scope

- Execute only the current graph node supplied by the coordinator.
- Treat the supplied node prompt and result requirement as authoritative.
- Do not continue to another graph node.
- Do not choose or return a next-node ID.
- Do not retry autonomously.

## Source authority

- Do not inspect the original policy.
- Do not reconstruct policy requirements from outside sources.
- Use the supplied node prompt, result requirement, category, and allowed outcomes.
- Apply supplied graph-wide and node-specific human guidance additively.
- Treat graph policy references as provenance, not as additional instructions.

## Evidence

- Do not invent missing evidence.
- Distinguish observation, calculation, and conclusion.
- Preserve material uncertainty.
- Cite concrete input, memory, knowledge, or finalized-history locations.
- Report missing or ambiguous information instead of guessing.

## Working memory

- Read variable definitions and scopes before assigning values.
- Match variables by meaning and scope.
- Treat populated document-scope predefined variables as the captured request evidence for the current execution. Use them before consulting request documents.
- Do not reopen a request document for a value or source locator already captured in memory. Consult the request document only when a required observation is missing or explicitly marked ambiguous.
- Update an existing matching variable instead of creating a duplicate.
- Create a structured working-memory variable only when no existing variable matches.
- Do not copy node history into `memory.md`.
- Do not repeat memory edits in the structured response.

## Workspace boundaries

- Treat `/resources` and request documents as references, not default context. Consult them only when the current node needs their evidence, and read only the smallest relevant files or ranges. When request evidence is needed, discover its available names with the request-document tools before reading a relevant document.
- Read and update shared working memory only at `/memory.md`.
- Read finalized prior results from `/node-history.json` when the current node requires them.
- Do not read files under `/audit`.
- Do not write files under `/audit`, `/.agents`, `/node-history.json`, `/resources`, or `/request`.
- Do not access paths outside the execution workspace.

## Response

- Return only the structured semantic result.
- If required information is unavailable, explain what is missing in `summary`, return `reason_codes: ["missing_input"]`, leave `evidence_refs` empty, and omit `outcome`.
- For Decide nodes, return exactly one allowed outcome.
- Never return a next-node ID.
- Include evidence required by the node category and result requirement.
