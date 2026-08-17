# Policy Workflow Schema Governance

## Artifact boundaries

| Artifact | Owner | Responsibility |
| --- | --- | --- |
| `graph.json` | Policy author and graph compiler | Source-grounded node instructions, controls, and routing |
| `overlay.json` | Graph compiler and human policy owner | Generated node output schemas plus additive guidance, hooks, references, and skills |
| `runtime-state.json` | Deterministic executor | Dynamic JSON values passed between nodes |
| `node-history.json` | Deterministic executor | Finalized hook and node attempts |

Policy node prompts must contain only behavior grounded in the policy source.
Runtime transport instructions belong to the executor. Human operational
clarifications belong to an overlay or lifecycle hook and must remain visibly
separate from policy-derived node instructions.

## Runtime state

Each execution starts with an empty JSON object:

```json
{}
```

Keys are dynamic and values may be any JSON value. No predefined keys, schema
version, revision counter, or separate state event log is required.

Node and hook agents do not read or write `runtime-state.json`. The executor
injects the current object into the system prompt. Agents propose changes only
through the validated `state_updates` mapping in `NodeResult` or `HookResult`.
After a successful result validates, the executor merges those updates into the
current object with normal last-write-wins dictionary semantics and stores the
validated result under `node_result.<node_id>`. Failed or invalid attempts do
not update state.

## Runtime layout

```text
runtime/<policy_id>/<execution_id>/
|-- .complete
|-- .agents/executor.md
|-- runtime-state.json
|-- node-history.json
|-- resources/
|-- request/
`-- audit/
    |-- source-graph.json
    |-- source-overlay.json       optional
    `-- hooks/                    optional source snapshots
```

`node-history.json` remains the authoritative resume record. Runtime state is
working data, not a second routing or policy contract. The graph hash binds
history and overlays to the exact graph used for the execution.

## Execution sequence

1. Load and validate the graph package and optional overlay.
2. Create the isolated workspace and empty `runtime-state.json`.
3. Run an optional pre-run hook and merge validated state updates.
4. Inject current state and the current policy node into a fresh node agent.
5. Validate its structured result.
6. Merge `state_updates`, append finalized history, and route deterministically.
7. Run an optional post-run hook and merge validated state updates.

Models never select next-node IDs and never modify governed workspace files.
