# 04 — Routing and Runtime State

## Routing

- Every entry exists, has no incoming route, and reaches an acyclic path.
- Each top-level or branch `next` contains zero or one node ID.
- A node cannot have incoming routes from multiple distinct predecessors.
- An empty `next` is terminal.
- Decide nodes have at least two source-supported outcomes, and at least two route differently.
- Resolve fan-out, fan-in, and branch-and-rejoin by absorption, safe serialization, or policy-faithful duplication. Otherwise stop and report the blocker without emitting a package.
- Record material topology changes in `topology_transformations`.

## Static Policy information

Definitions, constants, tables, and shared rules are Info items at authoring time. They are not executable graph nodes and do not travel through runtime state. Copy their exact source text into every consuming node prompt so each node is independently executable.

## Dynamic runtime state

Runtime state transports case-specific values between executed nodes:

- A producer returns values in `NodeResult.state_updates`.
- The executor validates the result, merges updates, and injects the full current JSON object into the next node prompt.
- Keys are dynamic and do not need a global predefined schema, version, or audit log.
- Per-node `output_schema` may constrain known state updates while allowing genuinely runtime-determined keys where necessary.
- Node prompts contain only Policy-grounded behavior. Generic instructions for reading injected state and returning updates belong to the executor prompt.

Do not use runtime state to carry static Policy prose, retry bookkeeping, routing choices, or hidden instructions.
