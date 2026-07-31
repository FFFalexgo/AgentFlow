# Subplan 1: Graph Contracts and Execution Workspace

## Scope

This subplan defines the runtime graph and overlay contracts, supported topology, execution workspace, and file ownership.

## Authoritative contracts

- `schema/graph.schema.json`
- `schema/overlay.schema.json`
- `schema/node-history.schema.json`
- `schema/GRAPH_SCHEMA.md`
- `schema/OVERLAY_SCHEMA.md`
- `schema/NODE_HISTORY_SCHEMA.md`
- `schema/MEMORY.md`

The initial examples are `data/paystub/adapted-graph.json` and `data/paystub/adapted-overlay.json`.

The executor receives one graph that is already prepared for execution and an optional additive overlay. Inside the execution workspace they are named `graph.json` and `overlay.json`. The executor does not distinguish among source, adapted, legacy, or effective graphs.

The original policy is not a runtime input. The graph remains authoritative for node prompts, result requirements, categories, branches, controls, and routing. The overlay may add graph guidance, node guidance, knowledge references, and skill bindings but cannot replace or modify graph-owned fields.

## Graph-construction bundle

Graph construction or adaptation produces:

```text
graph.json
memory.md
overlay.json (when supplied)
```

`memory.md` is a reviewed artifact created with the graph. It contains the predefined variable names, definitions, scopes, and empty value areas required by that graph.

The template contains the graph ID and an `<execution_id>` placeholder. The executor does not derive memory variables from the graph, YAML, node prompts, or runtime inputs.

## Object ownership model

Phase 1 uses three lifecycle objects and one input object:

- `PolicyGraph` is the immutable graph-and-overlay domain object.
- `ExecutionWorkspace` is the aggregate root for one execution.
- `HistorySession` is mutable durable history owned by one `ExecutionWorkspace`.
- `WorkspaceConfig` is initialization input only and owns no execution lifecycle.

`ExecutionWorkspace` contains the execution ID, canonical workspace paths, one `PolicyGraph`, and one `HistorySession`. It also owns access to the execution memory and inputs through its paths.

`PolicyGraph` and `HistorySession` do not dominate the complete execution. A `PolicyGraph` describes policy behavior and can be used to initialize more than one execution. A `HistorySession` belongs to exactly one execution. The workspace binds them together.

The Phase 3 coordinator owns control flow but receives the live `ExecutionWorkspace` as a run-scoped dependency rather than reconstructing graph, history, and paths independently.

## `PolicyGraph`

`PolicyGraph.load()` receives a graph source and an optional overlay source. Construction:

1. reads the graph bytes once;
2. decodes the graph as a UTF-8 JSON object;
3. validates graph schema and graph-aware contracts;
4. computes the canonical graph hash once;
5. optionally reads and validates the overlay against that exact graph; and
6. retains the validated documents and exact source bytes for the object lifetime.

The object exposes graph identity, node access, graph guidance, node guidance, merged knowledge references, and merged skill bindings through methods or read-only properties. It does not expose mutable internal documents.

The object does not perform traversal, retries, history writes, workspace creation, or agent invocation.

## Graph validation

`PolicyGraph.load()` validates `graph.json` against `schema/graph.schema.json` before the object can be used.

Schema validation errors contain:

- a stable error code;
- the JSON path;
- a concise message; and
- the invalid value when safe and useful.

Graph-aware validation checks:

- every entry node exists;
- every route target exists;
- every node is reachable from at least one entry;
- the graph is acyclic;
- Observe and Process nodes use `next`;
- Decide nodes use `branches`;
- routing shapes match node categories;
- policy references are structurally valid provenance;
- attempt controls are valid; and
- the graph satisfies the supported topology.

## Overlay validation

When an overlay is supplied to `PolicyGraph.load()`, construction validates it against `schema/overlay.schema.json`.

Graph-aware overlay validation checks:

- `target_graph.graph_id` matches the runtime graph;
- `target_graph.graph_hash` matches the canonical runtime graph hash;
- every overlay node ID exists in the graph; and
- the overlay cannot express changes to graph-owned fields.

`PolicyGraph` resolution rules:

- graph and overlay knowledge references are merged by `ref`;
- graph and overlay skill bindings are merged by `ref`;
- duplicate references are collapsed without changing their first-seen order; and
- graph prompts, result requirements, controls, routing, categories, and topology remain unchanged.

`PolicyGraph` resolves overlay additions for the requested node without changing its graph or overlay documents. It does not write an effective graph or another resolved-node artifact.

## Supported topology

The first implementation supports one or more independent linear paths.

```text
entry_a --> a_2 --> a_3

entry_b --> b_2 --> b_3
```

Entry paths execute sequentially in the order declared by `entry_nodes`.

Fan-out is rejected. The validator rejects an Observe or Process `next` array containing more than one node and a Decide branch whose `next` array contains more than one node.

Fan-in is rejected. The validator rejects any node with more than one incoming route.

These are executor limitations and do not change the general graph schema.

## Graph identity

`PolicyGraph` computes and retains the graph hash required by `node-history.schema.json`. `HistorySession` stores that identity in history metadata. The executor does not introduce other runtime hashes.

## Execution workspace

Each execution receives one isolated workspace:

```text
runtime/<policy_id>/<execution_id>/
|-- graph.json
|-- overlay.json (when supplied)
|-- AGENTS.md
|-- memory.md
|-- node-history.json
`-- inputs/
    `-- ...
```

LangGraph checkpoint storage is configured outside this file tree through its native checkpointer interface.

The in-process representation is an `ExecutionWorkspace`. It is the aggregate root for these files and exposes:

```python
@dataclass(slots=True)
class ExecutionWorkspace:
    execution_id: str
    paths: WorkspacePaths
    graph: PolicyGraph
    history: HistorySession
```

The exact implementation may add private state, but it must preserve this ownership boundary.

## Workspace initialization

`WorkspaceConfig` supplies:

- a validated `PolicyGraph` containing the runtime graph and optional overlay;
- the graph-bound `memory.md`;
- any primary inputs and optional Markdown knowledge.

`ExecutionWorkspace.initialize()`:

1. creates a temporary execution workspace;
2. writes the exact graph bytes retained by `PolicyGraph` to `graph.json`;
3. writes the exact overlay bytes to `overlay.json` when the graph has an overlay;
4. copies the packaged runtime guidance to `AGENTS.md`;
5. verifies that the supplied `memory.md` identifies the runtime graph and contains one execution-ID placeholder;
6. copies the template to `memory.md` while replacing only the execution-ID placeholder;
7. copies supplied inputs under `inputs/`;
8. creates `node-history.json` through `HistorySession.initialize()`;
9. validates the completed workspace;
10. atomically finalizes the temporary directory; and
11. returns a live `ExecutionWorkspace` containing the graph and history session.

Initialization cleans up the temporary workspace on any failure.

## Workspace loading and resume

`ExecutionWorkspace.load()` reconstructs one existing execution aggregate:

1. resolves and validates the canonical workspace paths;
2. loads `PolicyGraph` from workspace `graph.json` and optional `overlay.json`;
3. validates memory identity against the execution and graph;
4. loads `node-history.json` once through `HistorySession.load()`;
5. validates history execution and graph identity; and
6. returns the live aggregate.

Phase 3 resume reconstructs `ExecutionWorkspace` before loading and reconciling LangGraph scheduling checkpoints.

## File ownership

### `graph.json`

`PolicyGraph` owns the validated in-memory graph and retained source bytes. The coordinator accesses it through `ExecutionWorkspace.graph`. The Deep Agent does not need graph-file access because the coordinator supplies the current node.

### `overlay.json`

`PolicyGraph` owns the validated optional overlay. The coordinator requests applicable guidance and merged bindings through graph methods. The Deep Agent receives only the resolved additions for the current node.

### `AGENTS.md`

`AGENTS.md` contains stable node-agent instructions. It is loaded through the Deep Agents `memory=` argument and is read-only during execution.

### `memory.md`

`memory.md` is shared writable memory for all node attempts in one execution. It follows `schema/MEMORY.md`.

Graph construction owns predefined variable names, definitions, scopes, and initial value areas. The executor validates the template's memory format and graph ID, replaces its execution-ID placeholder, and otherwise preserves it unchanged.

The Deep Agent may update predefined value areas and the agent working-memory section according to the memory contract.

Changes made before a failed attempt remain available to retries.

### `node-history.json`

`node-history.json` is the executor-owned append-only record of finalized attempts. `ExecutionWorkspace.history` is the one live `HistorySession` allowed to update it. The Deep Agent may read it when a node requires prior results but cannot write it.

### `inputs/`

`inputs/` contains primary execution inputs and optional Markdown knowledge. No input manifest or custom input-reading tool is introduced.

## Acceptance criteria

- The example graph passes schema and graph-aware validation.
- Unsupported fan-out and fan-in return stable validation errors.
- Multiple independent entry paths are accepted.
- A matching overlay validates and an overlay targeting another graph is rejected.
- `PolicyGraph` reads graph and optional overlay sources once and retains their exact bytes and canonical identity.
- Graph and overlay knowledge and skill bindings merge deterministically by `ref`.
- Overlay guidance remains additive and graph-owned fields remain unchanged.
- A missing graph-bound `memory.md`, mismatched graph ID, malformed metadata block, or non-placeholder execution ID is rejected.
- Workspace initialization preserves the supplied `memory.md` byte-for-byte except for replacing `<execution_id>`.
- `ExecutionWorkspace.initialize()` returns a live aggregate containing its `PolicyGraph` and `HistorySession`.
- `ExecutionWorkspace.load()` reconstructs the same ownership boundary for an existing workspace.
- Workspace initialization produces contract-valid memory and schema-valid node-history files.
- Multiple history appends reuse one in-memory `HistorySession` without rereading the history file.
- The Deep Agent cannot write executor-owned or caller-owned files.
