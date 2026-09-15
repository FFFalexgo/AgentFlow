# Executor implementation documentation

This documentation describes the implementation in `src/executor`. The Python source, JSON Schemas, bundled runtime guidance, tests, and example fixtures are the source of truth.

## Documents

| Document | Purpose |
| --- | --- |
| [High-level architecture](architecture.md) | Components, execution and resume flows, workspace layout, trust boundaries, and important implementation characteristics. |
| [Data model and graph relationships](data-model.md) | Graph, overlay, node result, history, workspace data, validation rules, and relationship diagrams. |
| [Module and script reference](module-reference.md) | Per-script classes and functions, their responsibilities, inputs, outputs, and where they are used. |
| [Lifecycle hooks](hooks-design.md) | How to author pre-run and post-run hooks, supported APIs, configuration, execution, history, and trust boundaries. |
| [Node tools](node-tools.md) | Configure Python tools for individual nodes, validate sources, and load audited snapshots. |
| [AI providers](../ai-provider/README.md) | How to configure Codex app-server and OpenRouter. |

## Scope

The executor loads an already-authored policy graph package, creates or reloads an isolated execution workspace, invokes a bounded agent for one node at a time, validates the structured result, routes deterministically, and atomically records finalized attempts.

Graph authoring and policy-to-graph translation are outside this package. Workspace initialization is available through the Python API and the `init` CLI subcommand.

Detailed model-call recording is optional and disabled by default. Enable it for work performed by one run or resume command with:

```powershell
.\.venv\Scripts\python.exe -m executor run <workspace> --policy-package <package> --record-model-calls
.\.venv\Scripts\python.exe -m executor resume <workspace> --policy-package <package> --record-model-calls
```

Aggregate usage remains in `node-history.json`. The option creates or appends `model-calls.jsonl` with minimal successful-call token and latency records.

## Source map

| Area | Primary source |
| --- | --- |
| Python APIs | Import each symbol from its defining module below. |
| CLI | `src/executor/__main__.py`, `src/executor/cli.py` |
| Graph package | `src/executor/graph.py` |
| Workspace and persistence | `src/executor/workspace.py`, `src/executor/history.py` |
| Node contracts and prompt | `src/executor/node.py`, `src/executor/prompt.py` |
| Scheduling | `src/executor/runtime.py` |
| Shared coordinator assembly | `src/executor/runtime.py` |
| Agent boundary | `src/executor/agent/deepagent.py` |
| Codex provider | `src/codex_provider/model.py` |
| OpenRouter provider | `src/openrouter_provider/model.py` |
| Agent provider settings | `src/executor/settings.py`, `config/agents.toml` |
| Validation | `src/executor/validation.py` |
| Runtime agent instructions | `src/executor/guidance/executor.md` |
| Data contracts | `schema/graph.schema.json`, `schema/overlay.schema.json`, `schema/node-history.schema.json` |
