# Subplan 4: Testing and Delivery

This document defines the implementation roadmap and phase gates. The executable task sequence and current progress are maintained in [`../../DEEPAGENT_EXECUTOR_IMPLEMENTATION_PLAN.md`](../../DEEPAGENT_EXECUTOR_IMPLEMENTATION_PLAN.md).

## Scope

This subplan defines package layout, CLI behavior, deterministic tests, opt-in live tests, and implementation phases.

## Package layout

Start with:

```text
src/executor/
|-- __init__.py
|-- graph.py
|-- node.py
|-- validation.py
|-- workspace.py
|-- prompt.py
|-- history.py
|-- runtime.py
|-- cli.py
|-- agent/
|   `-- deepagent.py
`-- guidance/
    `-- executor.md
```

Tests live under:

```text
tests/executor/
```

Combine modules when fewer files are clearer.

## CLI

Initial commands:

```text
python -m executor validate <policy-graph-package>
python -m executor run <execution-workspace> --policy-package <policy-graph-package>
python -m executor resume <execution-workspace> --policy-package <policy-graph-package>
python -m executor inspect <execution-workspace> --policy-package <policy-graph-package>
```

For a new run, the caller first initializes the execution workspace through `ExecutionWorkspace.initialize()` with the policy graph package, execution inputs, and any custom skill-source overrides. The `run`, `resume`, and `inspect` commands reload that workspace using the separately supplied original policy graph package; audit snapshots are never runtime inputs. Repeat `--skill-source REF=PATH` for any custom skill-source overrides required by graph bindings.

## Graph and workspace tests

- valid single-entry linear graph;
- valid multiple-entry independent linear paths;
- invalid graph shape;
- unknown entry node;
- unknown route target;
- cycle;
- unreachable node;
- fan-out rejected;
- fan-in rejected;
- invalid category routing;
- invalid attempt controls;
- valid overlay;
- overlay graph-ID mismatch;
- overlay graph-hash mismatch;
- unknown overlay node;
- deterministic graph and overlay knowledge merge;
- deterministic graph and overlay skill merge;
- overlay application leaves graph-owned fields unchanged;
- `PolicyGraph` resolves one package root and loads graph and optional overlay once;
- `PolicyGraph` retains the package root, named source paths, and canonical graph identity;
- `PolicyGraph` exposes deterministic node guidance, knowledge, and skill resolution;
- `ExecutionWorkspace` initialization;
- `ExecutionWorkspace` loading for an existing execution;
- the workspace aggregate contains one `PolicyGraph` and one `HistorySession`;
- workspace paths are derived directly from one root;
- source graph, overlay, and memory-template bytes are preserved under audit-only names;
- memory-file execution-ID substitution;
- `memory.md` preservation apart from the execution-ID placeholder;
- successful initialization writes `.complete` last;
- failed initialization retains the final incomplete directory without `.complete`;
- loading rejects incomplete workspaces and mismatched graph packages;
- no temporary or staging workspace directory is created; and
- `HistorySession` initialization and loading;
- multiple appends do not reread `node-history.json`;
- failed appends roll back in-memory state and preserve the file.

## Runtime executor guidance tests

- current-node scope is explicit;
- original-policy reading is prohibited;
- traversal and retry are prohibited;
- workspace ownership is explicit;
- memory rules match `schema/MEMORY.md`; and
- response rules match graph categories.

## Deep Agents configuration tests

- `config/agents.toml` loads named agent model profiles;
- omitted profile keys default to their model strings;
- malformed or incomplete profiles fail validation;
- `system_prompt=` combines `/.agents/executor.md` with the node instruction;
- `memory=` loads only `/memory.md`;
- the default Deep Agents prompt remains appended by the SDK;
- `FilesystemBackend` is rooted at the execution workspace;
- allowed files are readable;
- only `/memory.md` is writable;
- audit-only graph, overlay, and memory-template snapshots are inaccessible to the agent;
- paths outside the workspace are inaccessible;
- `execute` is absent;
- `task` is absent;
- native structured output returns `NodeResult`;
- attempt thread IDs are unique; and
- retries reload the current memory file.

## Prompt tests

- complete Observe message snapshot;
- complete Process message snapshot;
- complete Decide message snapshot;
- node prompt preserved verbatim;
- result requirement preserved verbatim;
- declared outcomes included without downstream node IDs;
- graph-wide overlay guidance included when non-empty;
- node overlay guidance included when non-empty;
- graph guidance precedes node guidance;
- empty overlay guidance omitted;
- graph prompt and result requirement remain unchanged;
- stable rules are not repeated;
- filesystem instructions are not repeated;
- memory and history instructions are not repeated;
- retry controls are excluded; and
- response field instructions are not repeated.

## Coordinator tests with a fake agent

- coordinator state is reconstructed from `ExecutionWorkspace.graph` and finalized history;
- multiple entry paths execute in declared order;
- Observe routing;
- Process routing;
- Decide routing;
- terminal path transition;
- business `failed` outcome;
- invalid outcome control;
- missing-input control;
- invocation-error control;
- retry numbering;
- retry exhaustion;
- failed-attempt memory persistence;
- final disposition using finalized history; and
- schema-valid history after each attempt.

## Checkpoint tests

- Deep Agent attempt state is persisted through its native SQLite checkpointer;
- resume reconstructs scheduling position from finalized history;
- finalized attempts do not restart;
- a checkpointed attempt without finalized history is recorded as interrupted once;
- an attempt interrupted before its first Deep Agent checkpoint reruns with the same attempt number;
- SQLite contains only Deep Agent attempt threads; and
- no coordinator checkpoint or custom checkpoint file is created.

## Live tests

Live model tests are opt-in and excluded from ordinary pytest runs.

The first live test executes one representative node. The complete paystub graph runs only after the deterministic coordinator and fixture-backed tests pass.

## Implementation phases

### Phase 1: graph and history contracts

Deliver `PolicyGraph`, schema and graph-aware validation, optional overlay binding, deterministic reference resolution, topology enforcement, the `ExecutionWorkspace` aggregate, workspace initialization and loading, and the workspace-owned `HistorySession` with atomic writes.

Exit condition: the example graph validates, unsupported topology returns clear errors, a workspace owns one graph and history session, and fixture-backed history remains schema-valid without repeated history-file reads.

### Phase 2: runtime agent contract

Deliver runtime `/.agents/executor.md`, combined system-prompt construction, native working-memory loading, filesystem permissions, shell and subagent removal, graph-and-overlay skill binding, `NodeResult`, additive overlay guidance assembly, and fake-agent boundaries.

Exit condition: complete Observe, Process, and Decide messages pass review, and configuration tests prove the intended Deep Agents capability boundary.

### Phase 3: direct execution coordinator

Deliver a direct execution loop, sequential entry scheduling, complete attempt lifecycle, deterministic routing, graph controls, Deep Agent checkpoint inspection, and history-based resume behavior.

Exit condition: fixture-backed independent paths execute and resume without duplicate attempts or a custom checkpoint document.

### Phase 4: paystub fixture

Deliver a paystub execution workspace created from its graph-bound `memory.md` and overlay, representative inputs and optional knowledge, fixture-backed results, and a final-disposition history test.

Exit condition: completed checks have traceable evidence and missing resources follow graph controls.

### Phase 5: opt-in live execution

Deliver configured model invocation and one live node test before attempting the complete paystub graph.

Exit condition: a live attempt uses only allowed capabilities and returns a valid structured result.
