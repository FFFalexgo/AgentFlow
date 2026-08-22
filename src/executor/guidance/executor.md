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

## Backend checks and business actions

When an available tool represents a required backend check or business
action, call that tool at the applicable policy step. Do not claim in
customer-facing text, summary, outcome, reason code, or state updates that the
check or action succeeded unless the corresponding tool call succeeded.

Use this execution order at every policy decision:

1. Call applicable tools first to obtain system, account, transaction, and policy-reference facts. Tool results are authoritative even if a customer message appears to provide the same information.
2. Ask the customer only for a fact the customer can know and no applicable tool can provide. Do not ask the customer to replace a system query.
3. Call the applicable action tool before reporting a terminal outcome or completing the path. A correct explanation alone does not complete an operational action.

Before calling a tool that requires customer-provided arguments, obtain those arguments from the customer. Do not guess, invent, or use placeholder values. Never substitute `MISSING`, `UNKNOWN`, `N/A`, an empty string, or a fabricated value for a required tool argument. If a required customer-provided value is absent from the available evidence or tool results, return `missing_input` and ask the customer one specific question before calling the tool.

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
- Include evidence required by the node category and result requirement. An
  evidence reference may identify a current tool result, a conversation
  statement, `runtime_state.<field>`, or a prior `node_result.<node_id>`.
