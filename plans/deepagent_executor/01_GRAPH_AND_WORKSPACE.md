# Subplan 1: Graph Contracts and Execution Workspace

## Scope

This subplan defines the runtime graph contract, supported topology, execution workspace, and file ownership.

## Authoritative contracts

- `schema/graph.schema.json`
- `schema/node-history.schema.json`
- `schema/GRAPH_SCHEMA.md`
- `schema/NODE_HISTORY_SCHEMA.md`
- `schema/MARKDOWN_MEMORY.md`

The initial example is `data/paystub/adapted-graph.json`.

The executor receives one graph that is already prepared for execution. Inside the execution workspace it is named `graph.json`. The executor does not distinguish among source, adapted, legacy, or effective graphs.

The original policy is not a runtime input. The node prompt, result requirement, category, branches, controls, knowledge references, and skill bindings in `graph.json` are the runtime contract.

## Graph validation

The executor validates `graph.json` against `schema/graph.schema.json` before invoking a model.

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

The executor computes the graph hash required by `node-history.schema.json` and stores it in node-history metadata. It does not introduce other runtime hashes.

## Execution workspace

Each execution receives one isolated workspace:

```text
runtime/<policy_id>/<execution_id>/
|-- graph.json
|-- AGENTS.md
|-- MEMORY.md
|-- node-history.json
`-- inputs/
    `-- ...
```

LangGraph checkpoint storage is configured outside this file tree through its native checkpointer interface.

## Workspace initialization

The caller supplies:

- the runtime graph;
- a `MEMORY.md` template or initialized memory file; and
- any primary inputs and optional Markdown knowledge.

The executor:

1. creates the execution workspace;
2. copies the runtime graph to `graph.json`;
3. copies the packaged runtime guidance to `AGENTS.md`;
4. initializes `MEMORY.md` with the execution and graph metadata required by `schema/MARKDOWN_MEMORY.md`;
5. copies supplied inputs under `inputs/`;
6. initializes `node-history.json`; and
7. validates the completed workspace before execution.

## File ownership

### `graph.json`

The coordinator reads `graph.json`. The Deep Agent does not need access because the coordinator supplies the current node.

### `AGENTS.md`

`AGENTS.md` contains stable node-agent instructions. It is loaded through the Deep Agents `memory=` argument and is read-only during execution.

### `MEMORY.md`

`MEMORY.md` is shared writable working memory for all node attempts in one execution. It follows `schema/MARKDOWN_MEMORY.md`.

The executor owns metadata and initialization. The Deep Agent may update predefined value areas and the agent working-memory section according to the memory contract.

Changes made before a failed attempt remain available to retries.

### `node-history.json`

`node-history.json` is the executor-owned append-only record of finalized attempts. The Deep Agent may read it when a node requires prior results but cannot write it.

### `inputs/`

`inputs/` contains primary execution inputs and optional Markdown knowledge. No input manifest or custom input-reading tool is introduced.

## Acceptance criteria

- The example graph passes schema and graph-aware validation.
- Unsupported fan-out and fan-in return stable validation errors.
- Multiple independent entry paths are accepted.
- Workspace initialization produces schema-valid memory and node-history files.
- The Deep Agent cannot write executor-owned or caller-owned files.
