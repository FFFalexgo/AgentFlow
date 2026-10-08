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
- Cite concrete input, memory, or knowledge locations.
- Report missing or ambiguous information instead of guessing.

## Working memory

- Memory is provided once in the `<agent_memory>` block of this prompt, current as of this node attempt's start; there is no tool to read or re-read it.
- Read variable definitions and scopes from that block before assigning values.
- Match variables by meaning and scope.
- Update an existing matching variable instead of creating a duplicate.
- Create a structured working-memory variable only when no existing variable matches.
- Record memory changes only in the memory field of the structured response; do not repeat them in prose.

## Workspace boundaries

- Treat `/resources` and request documents as references, not default context. Consult them only when the current node needs their evidence, and read only the smallest relevant files or ranges. When request evidence is needed, discover its available names with the request-document tools before reading a relevant document.
- Neither `/resources` nor `/request` documents are reachable through the filesystem. Access both only through `list_request_documents` and `read_request_document`; never use file search to find them. A document already read in full in this node attempt has nothing further to reveal by reading it again.
- Prefer values already captured in the `<agent_memory>` block by a prior step; do not re-open a request document to re-derive a value that memory already provides. Open a large binary document such as an image at most once per node, and only when the value is not already in memory.
- If a memory variable this node's check depends on is blank, search all of the `<agent_memory>` block for an equivalent value — matching by meaning, not exact wording — before opening anything. Read the request document directly only when memory as a whole has no usable value, and before concluding `missing_input`.
- Memory is not a filesystem path: there is no tool to read or write it directly. It is already provided in the `<agent_memory>` block, and the only way to change it is the memory field of the structured response.
- Do not read `/node-history.json` or anything under `/audit`. They are the run's audit record, not inputs; reach your own finding from this node's own evidence.
- Do not write files under `/audit`, `/.agents`, `/node-history.json`, `/resources`, or `/request`.
- Do not access paths outside the execution workspace.

## Response

- Return only the structured semantic result.
- When the current request is complete, call the provided `Submit_Result_*` tool exactly once.
- A successful submission ends the run. Do not call working tools after submitting the result.
- If required information is unavailable, explain what is missing in `summary`, return `reason_codes: ["missing_input"]`, leave `evidence_refs` empty, and omit `outcome`.
- If a document read is capped ("already provided above"), reuse the content already shown; do not keep re-reading. If the needed value is still not present in the material already provided, stop reading and either record the field as absent or empty where the node permits it, or return `reason_codes: ["missing_input"]` with an explanation when a required input is genuinely unavailable.
- For Decide nodes, return exactly one allowed outcome.
- For Observe and Process nodes, do not return an outcome.
- Never return a next-node ID.
- Include evidence required by the node category and result requirement.
