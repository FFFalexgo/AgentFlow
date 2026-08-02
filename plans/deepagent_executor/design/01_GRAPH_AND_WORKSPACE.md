# Subplan 1: Graph Contracts and Execution Workspace

## Scope

This subplan defines the policy graph package, graph and overlay contracts, supported topology, execution workspace, completion boundary, and file ownership.

## Authoritative contracts

- `schema/graph.schema.json`
- `schema/overlay.schema.json`
- `schema/node-history.schema.json`
- `schema/GRAPH_SCHEMA.md`
- `schema/OVERLAY_SCHEMA.md`
- `schema/NODE_HISTORY_SCHEMA.md`
- `schema/MEMORY.md`

The canonical offline-generated paystub fixture is `fixtures/paystub/`. It contains the policy graph package used by executor tests without runtime references or user inputs.

The original policy is not a runtime input. The graph remains authoritative for node prompts, result requirements, categories, branches, controls, and routing. The overlay may add graph guidance, node guidance, knowledge references, and skill bindings but cannot replace or modify graph-owned fields.

## Policy graph package

Graph construction or adaptation produces one package:

```text
<policy-graph-package>/
|-- graph.json
|-- memory.md
|-- overlay.json (when supplied)
`-- skills/
    `-- <skill-name>/SKILL.md
```

The executor resolves `skills/` as the default source for graph and overlay skill bindings. A binding such as `skill://extract_fields@1.0.0` defaults to `skills/extract_fields/SKILL.md`. Callers may override individual bindings with custom skill directories. When `SKILL.md` declares `metadata.version`, it must equal the binding version; when it omits that metadata, the executor does not enforce a version. Other package content is outside the package contract. In particular, an `artifacts/` subdirectory is ignored and is not copied into an execution workspace.

Package `memory.md` is a reviewed template created with the graph. It contains the graph ID, one `<execution_id>` placeholder, and the predefined variable names, definitions, scopes, and empty value areas required by that graph. The executor does not derive memory variables from the graph, policy, node prompts, or runtime inputs.

## Object ownership model

Phase 1 uses three lifecycle objects:

- `PolicyGraph` is the immutable graph-package domain object.
- `ExecutionWorkspace` is the aggregate root for one execution.
- `HistorySession` is mutable durable history owned by one `ExecutionWorkspace`.

`PolicyGraph` describes policy behavior and can initialize more than one execution. `HistorySession` belongs to exactly one execution. `ExecutionWorkspace` binds a separately loaded graph to one execution ID, one root path, one live history session, working memory, copied inputs, and audit-only package snapshots.

The Phase 3 coordinator owns control flow but receives the live `ExecutionWorkspace` as a run-scoped dependency. It does not reconstruct graph, history, or paths independently.

## `PolicyGraph`

`PolicyGraph.load(package_root)`:

1. resolves the package root;
2. requires root-level `graph.json` and `memory.md`;
3. detects optional root-level `overlay.json`;
4. loads and validates the graph once;
5. computes the canonical graph hash once;
6. loads and validates the optional overlay once; and
7. resolves the package's default `skills/` directory; and
8. retains the package root, source paths, validated documents, and graph identity for the object lifetime.

The object exposes graph identity, node access, graph guidance, node guidance, merged knowledge references, and merged skill bindings through methods or read-only properties. It does not expose mutable internal documents.

The object does not perform traversal, retries, history writes, workspace creation, or agent invocation.

## Graph validation

`PolicyGraph.load()` validates package `graph.json` against `schema/graph.schema.json` before the object can be used.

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

When the package contains `overlay.json`, `PolicyGraph.load()` validates it against `schema/overlay.schema.json` and checks:

- `target_graph.graph_id` matches the graph;
- `target_graph.graph_hash` matches the canonical graph hash;
- every overlay node ID exists in the graph; and
- the overlay cannot express changes to graph-owned fields.

Graph and overlay knowledge references and skill bindings are merged by `ref`. Graph order is preserved, overlay-only additions follow, and duplicate references are collapsed by first occurrence. Graph prompts, result requirements, controls, routing, categories, and topology remain unchanged.

## Supported topology

The first implementation supports one or more independent linear paths.

```text
entry_a --> a_2 --> a_3

entry_b --> b_2 --> b_3
```

Entry paths execute sequentially in the order declared by `entry_nodes`.

Fan-out is rejected. An Observe or Process `next` array and a Decide branch `next` array may contain at most one node. Fan-in is rejected when a node has more than one incoming route.

These are executor limitations and do not change the general graph schema.

## Graph identity

`PolicyGraph` computes and retains the graph hash required by `node-history.schema.json`. `HistorySession` stores that identity in history metadata. Audit snapshots preserve original bytes and do not introduce another runtime graph identity.

## Execution workspace

Each execution receives one isolated workspace:

```text
runtime/<policy_id>/<execution_id>/
|-- .complete
|-- .agents/
|   `-- executor.md
|-- memory.md
|-- node-history.json
|-- inputs/
|   `-- ...
`-- audit/
    |-- langgraph-checkpoints.sqlite (after an agent attempt)
    |-- source-graph.json
    |-- source-memory-template.md
    `-- source-overlay.json (when supplied)
```

The `source-*` files under `audit/` are byte-preserved package snapshots for inspection. They are not runtime graph, overlay, or memory inputs. `audit/langgraph-checkpoints.sqlite` is different: it is a mutable database of raw LangGraph attempt state. Root `memory.md` is the execution's writable working copy.

The in-process representation is:

```python
@dataclass(slots=True)
class ExecutionWorkspace:
    execution_id: str
    root: Path
    graph: PolicyGraph
    history: HistorySession
```

## Workspace initialization

`ExecutionWorkspace.initialize()` receives three required keyword arguments:

- `execution_id`;
- `source_inputs_directory`; and
- a separately loaded and validated `PolicyGraph`.

The optional `workspace_store_root` defaults to the project's `runtime/` directory. Supplying it explicitly overrides that default, primarily for isolated tests or an external runtime store. Optional `skill_directories` maps individual `skill://<name>@<version>` bindings to custom native skill-source roots. Each source root contains `<name>/SKILL.md`. These sources may be outside the input tree and override package defaults without being copied.

Initialization:

1. validates the execution ID;
2. creates the final `runtime/<policy_id>/<execution_id>/` directory directly;
3. validates the package default skill source and optional custom binding sources without copying them;
4. creates `.agents/`, `audit/`, and `inputs/` directly under that root;
5. copies graph, memory-template, and optional overlay sources to their audit-only names without reserialization;
6. copies the packaged executor system prompt to `.agents/executor.md`;
7. confirms that package `memory.md` contains exactly one execution-ID placeholder;
8. creates root `memory.md` while replacing only that placeholder;
9. copies supplied execution inputs under `inputs/`;
10. creates and validates `node-history.json` through `HistorySession.initialize()`;
11. writes `.complete` with the fixed completion value; and
12. returns the live workspace.

The executor does not create, rename, move, or recursively delete a temporary or staging workspace directory. If initialization fails after the final directory is created, the executor leaves that incomplete directory intact, does not write a valid `.complete`, and reports its exact location. A later initialization never overwrites either a complete or incomplete workspace with the same execution ID.

## Workspace loading and resume

`ExecutionWorkspace.load()` receives the workspace root, execution ID, and separately loaded original `PolicyGraph`.

Loading:

1. validates execution and policy directory identities;
2. rejects a workspace without an exact valid `.complete` marker;
3. verifies required executor-used workspace paths;
4. loads `node-history.json` once through `HistorySession.load()`;
5. validates history execution and graph identity; and
6. returns the live aggregate.

Phase 3 resume reconstructs `PolicyGraph` from the original package and then reconstructs `ExecutionWorkspace` before loading and reconciling LangGraph scheduling checkpoints.

## File ownership

### `audit/source-graph.json`

This file is an immutable audit snapshot and is not loaded for execution. The coordinator uses `ExecutionWorkspace.graph`, which remains the separately loaded `PolicyGraph` from the original package.

### `audit/source-overlay.json`

When present, this file is an immutable audit snapshot and is not loaded for execution. The coordinator requests guidance and merged bindings from `ExecutionWorkspace.graph`.

### `audit/source-memory-template.md`

This file preserves the exact graph-package memory template for audit. It is read-only and is not agent working memory.

### `audit/langgraph-checkpoints.sqlite`

`NodeExecutor` creates this database on the first attempt and uses the official SQLite checkpointer for raw LangGraph messages, intermediate writes, and execution state. The database is supporting audit and debugging material, not the stable executor record. `node-history.json` remains the validated record of finalized attempts. Agents cannot read or write the checkpoint database.

### `.agents/`

`.agents/` contains one named system-prompt file for each agent role used in the execution. The current executor role uses `.agents/executor.md`. The executor reads that file, appends the current node instruction, and passes the combined string through Deep Agents' `system_prompt=` argument. Agents cannot modify prompt files during execution.

### `memory.md`

Root `memory.md` is shared writable memory for all node attempts in one execution. Workspace initialization creates it from package `memory.md`, replaces the execution-ID placeholder, and otherwise preserves the template unchanged.

The Deep Agent may update predefined value areas and the agent working-memory section according to `schema/MEMORY.md`. Changes made before a failed attempt remain available to retries.

### `node-history.json`

`node-history.json` is the executor-owned append-only record of finalized attempts. `ExecutionWorkspace.history` is the one live `HistorySession` allowed to update it. The Deep Agent may read it but cannot write it.

Individual history updates retain their separate temporary-file and atomic-replacement behavior. This protects an existing valid history file and does not create a temporary workspace directory.

### `inputs/`

`inputs/` contains copied primary execution inputs and optional knowledge. Skill resolution never searches this directory. No input manifest or custom input-reading tool is introduced.

### Virtual `/skills/`

No physical `skills/` directory is created in the execution runtime. `ExecutionWorkspace` retains the package default source and optional per-binding custom source paths. `NodeExecutor` mounts those sources read-only below virtual `/skills/`. Resume callers supply the same custom source configuration to `ExecutionWorkspace.load()`; package defaults come from the separately loaded `PolicyGraph`.

### `.complete`

`.complete` is written last after all workspace files are created and validated. Its absence or invalid content means the workspace is incomplete and cannot be loaded. It is a publication marker, not an execution-status record.

## Acceptance criteria

- The example graph passes schema and graph-aware validation.
- Unsupported fan-out and fan-in return stable validation errors.
- Multiple independent entry paths are accepted.
- A matching overlay validates and an overlay targeting another graph is rejected.
- `PolicyGraph` resolves one package root and retains named sources and canonical identity.
- Graph and overlay knowledge and skill bindings merge deterministically by `ref`.
- Overlay guidance remains additive and graph-owned fields remain unchanged.
- A package without named `graph.json` or `memory.md` is rejected.
- A memory template without exactly one execution-ID placeholder is rejected during workspace initialization.
- Workspace initialization preserves audit copies byte for byte and changes only `<execution_id>` in root working memory.
- Workspace initialization uses the final directory directly and never creates a staging workspace.
- Failed initialization retains an inspectable incomplete directory without a valid `.complete` marker.
- Workspace loading rejects incomplete workspaces and does not read audit snapshots as runtime inputs.
- `ExecutionWorkspace` returns a live aggregate containing its supplied graph and one history session.
- Multiple history appends reuse one in-memory session without rereading `node-history.json`.
- Individual history writes remain atomic and preserve the previous valid file on failure.
- The Deep Agent cannot write executor-owned, audit-only, or caller-owned files.
