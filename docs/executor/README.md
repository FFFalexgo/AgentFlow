# Executor implementation documentation

This documentation describes the implementation in `src/executor` at repository commit `1716df0482e0474767761fccd9ade04b63ccf886`. The Python source, JSON Schemas, bundled runtime guidance, tests, and example fixtures were treated as the source of truth.

## Documents

| Document | Purpose |
| --- | --- |
| [High-level architecture](architecture.md) | Components, execution and resume flows, workspace layout, trust boundaries, and important implementation characteristics. |
| [Data model and graph relationships](data-model.md) | Graph, overlay, node result, history, workspace data, validation rules, and relationship diagrams. |
| [Module and script reference](module-reference.md) | Per-script classes and functions, their responsibilities, inputs, outputs, and where they are used. |
| [Lifecycle hooks](hooks-design.md) | How to author pre-run and post-run hooks, supported APIs, configuration, execution, history, and trust boundaries. |

## Scope

The executor loads an already-authored policy graph package, creates or reloads an isolated execution workspace, invokes a bounded agent for one node at a time, validates the structured result, routes deterministically, stages finalized attempts, and atomically publishes the completed history.

Graph authoring and policy-to-graph translation are outside this package. Workspace initialization is available through the Python API but is not currently exposed as a CLI subcommand.

## Source map

| Area | Primary source |
| --- | --- |
| Python APIs | Import each symbol from its defining module below. |
| CLI | `src/executor/__main__.py`, `src/executor/cli.py` |
| Graph package | `src/executor/graph.py` |
| Workspace and persistence | `src/executor/workspace/`, `src/executor/workspace/history.py` |
| Node contracts and prompt | `src/executor/node/`, `src/executor/prompt/` |
| Scheduling | `src/executor/runtime.py` |
| Shared coordinator assembly | `src/executor/runtime.py` |
| Agent boundary | `src/executor/node/node_executor.py` |
| Validation | `src/executor/validation.py` |
| Runtime agent instructions | `src/executor/prompt/executor.md` |
| Data contracts | `schema/graph.schema.json`, `schema/overlay.schema.json`, `schema/node-history.schema.json` |
