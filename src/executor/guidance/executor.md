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
- Cite concrete input, runtime-state, knowledge, or finalized-history locations.
- Report missing or ambiguous information instead of guessing.

## Incremental conversations

- Conversation evidence may arrive over multiple updates.
- Use the conversation to establish case facts, customer intent, and prior interaction. When those facts satisfy the current policy step, execute the step's required decision or action; do not wait for a later conversation message merely reporting that the action was performed.
- A later dispute-agent message may describe an action completed by an earlier graph node. Treat that as confirmation and new context, not as a prerequisite that the earlier node should have waited for.
- Complete the current node only when the conversation seen so far supports its result.
- When it does not, return `reason_codes: ["missing_input"]`; the coordinator will keep the graph on the current node until more conversation arrives. Write `summary` as one concise, direct question or request that a bank agent can say to the customer to obtain the missing information. Ask only for information the customer can reasonably know; use an available tool for backend facts.
- Do not treat the end of one update as the end of the full conversation.

## Runtime state

- The executor injects the current runtime-state JSON into every node prompt.
- Every validated prior `NodeResult` is available under `node_result.<node_id>`.
- Use existing state values before consulting request documents again.
- Use `state_updates` only for additional concise values that are not already clear in the node result.
- Keys are dynamic; prefer short descriptive names and reuse an existing key when its meaning matches.
- Keep values concise and JSON-serializable. Do not copy node history into state.
- The executor owns persistence. Do not read or write a runtime-state file.

## Workspace boundaries

- Treat `/resources` and request documents as references, not default context. Consult them only when the current node needs their evidence, and read only the smallest relevant files or ranges. When request evidence is needed, discover its available names with the request-document tools before reading a relevant document.
- Read finalized prior results from `/node-history.json` when the current node requires them.
- Do not read files under `/audit`.
- Do not write files under `/audit`, `/.agents`, `/node-history.json`, `/resources`, or `/request`.
- Do not access paths outside the execution workspace.

## Response

- Return only the structured semantic result.
- If required information is unavailable, ask for it directly in `summary`, return `reason_codes: ["missing_input"]`, leave `evidence_refs` empty, and omit `outcome`.
- For Decide nodes, return exactly one allowed outcome.
- Never return a next-node ID.
- Include evidence required by the node category and result requirement.
