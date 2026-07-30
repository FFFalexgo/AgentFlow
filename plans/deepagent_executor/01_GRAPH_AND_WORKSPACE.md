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

## Overlay validation

When an overlay is supplied, the executor validates it against `schema/overlay.schema.json`.

Graph-aware overlay validation checks:

- `target_graph.graph_id` matches the runtime graph;
- `target_graph.graph_hash` matches the canonical runtime graph hash;
- every overlay node ID exists in the graph;
- graph and overlay knowledge references are merged by `ref`;
- graph and overlay skill bindings are merged by `ref`;
- duplicate references are collapsed without changing their first-seen order; and
- overlay application does not change graph prompts, result requirements, controls, routing, categories, or topology.

The executor resolves the overlay additions for the current node immediately before its attempt. It does not write an effective graph or another resolved-node artifact.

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
|-- overlay.json (when supplied)
|-- AGENTS.md
|-- memory.md
|-- node-history.json
`-- inputs/
    `-- ...
```

LangGraph checkpoint storage is configured outside this file tree through its native checkpointer interface.

## Workspace initialization

The caller supplies:

- the runtime graph and its graph-bound `memory.md`;
- an optional overlay;
- any primary inputs and optional Markdown knowledge.

The executor:

1. creates the execution workspace;
2. copies the runtime graph to `graph.json`;
3. validates and copies the optional overlay to `overlay.json`;
4. copies the packaged runtime guidance to `AGENTS.md`;
5. verifies that the supplied `memory.md` identifies the runtime graph and contains one execution-ID placeholder;
6. copies the template to `memory.md` while replacing only the execution-ID placeholder;
7. copies supplied inputs under `inputs/`;
8. initializes `node-history.json`; and
9. validates the completed workspace before execution.

## File ownership

### `graph.json`

The coordinator reads `graph.json`. The Deep Agent does not need access because the coordinator supplies the current node.

### `overlay.json`

The coordinator reads the optional `overlay.json`. The Deep Agent receives only the applicable guidance and merged bindings for the current node.

### `AGENTS.md`

`AGENTS.md` contains stable node-agent instructions. It is loaded through the Deep Agents `memory=` argument and is read-only during execution.

### `memory.md`

`memory.md` is shared writable memory for all node attempts in one execution. It follows `schema/MEMORY.md`.

Graph construction owns predefined variable names, definitions, scopes, and initial value areas. The executor validates the template's memory format and graph ID, replaces its execution-ID placeholder, and otherwise preserves it unchanged.

The Deep Agent may update predefined value areas and the agent working-memory section according to the memory contract.

Changes made before a failed attempt remain available to retries.

### `node-history.json`

`node-history.json` is the executor-owned append-only record of finalized attempts. The Deep Agent may read it when a node requires prior results but cannot write it.

### `inputs/`

`inputs/` contains primary execution inputs and optional Markdown knowledge. No input manifest or custom input-reading tool is introduced.

## Acceptance criteria

- The example graph passes schema and graph-aware validation.
- Unsupported fan-out and fan-in return stable validation errors.
- Multiple independent entry paths are accepted.
- A matching overlay validates and an overlay targeting another graph is rejected.
- Graph and overlay knowledge and skill bindings merge deterministically by `ref`.
- Overlay guidance remains additive and graph-owned fields remain unchanged.
- A missing graph-bound `memory.md`, mismatched graph ID, malformed metadata block, or non-placeholder execution ID is rejected.
- Workspace initialization preserves the supplied `memory.md` byte-for-byte except for replacing `<execution_id>`.
- Workspace initialization produces contract-valid memory and schema-valid node-history files.
- The Deep Agent cannot write executor-owned or caller-owned files.
