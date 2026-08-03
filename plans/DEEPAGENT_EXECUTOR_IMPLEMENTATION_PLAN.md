# Deep Agents Executor Implementation Plan

## Purpose

This document defines the ordered implementation work for the Deep Agents graph executor.

The design documents define what the finished system must do:

1. [Graph contracts and execution workspace](deepagent_executor/design/01_GRAPH_AND_WORKSPACE.md)
2. [Deep Agent runtime and node instruction](deepagent_executor/design/02_DEEP_AGENT_RUNTIME.md)
3. [Direct execution, controls, and history](deepagent_executor/design/03_WORKFLOW_AND_HISTORY.md)
4. [Testing and delivery roadmap](deepagent_executor/design/04_TESTING_AND_DELIVERY.md)

Implementation follows the phases in the testing and delivery roadmap. It does not follow the design documents one by one.

## Execution rules

- Complete phases in order.
- Do not start integrated work for the next phase until the current gate passes.
- Keep implementation details in code and contract details in the design documents.
- Use deterministic fixtures through Phase 4.
- Keep live model tests opt-in until Phase 5.
- Add focused tests with every meaningful behavior change.
- Run focused tests and the complete suite at every phase gate.
- Prefer direct functions and small modules over new frameworks or compatibility layers.

## Cross-phase boundaries

These boundaries resolve requirements that appear in more than one design document.

- Phase 1 implements overlay validation and reference merging. Phase 2 maps validated skill bindings to native Deep Agents skills.
- Phase 1 implements schema-valid atomic history writes. Phase 3 adds graph-aware attempt, result, and routing cross-validation.
- Phase 1 establishes `PolicyGraph`, `ExecutionWorkspace`, and `HistorySession`. Phase 3 coordinates them directly without an outer workflow.
- Phase 1 uses small deterministic graph, overlay, memory, and history fixtures. Phase 4 integrates the complete paystub bundle.
- Phase 2 constructs one isolated node attempt. Phase 3 owns traversal, retries, controls, and resume.
- Phase 4 adds the CLI after the deterministic runtime exists.

## Current status

Phase 4 implementation is in progress. The Phase 1 through Phase 3 gates pass with deterministic offline tests.

Completed:

- Graph loading and JSON Schema validation.
- Stable graph validation issues.
- Entry-node, route-target, provenance, and segment validation.
- Reachability and cycle validation.
- Fan-out and fan-in rejection.
- Multiple independent entry-path validation.
- Canonical graph hashing.
- Workspace initialization.
- Memory-file copying with execution-ID substitution.
- Empty node-history initialization and workspace validation.
- Overlay loading, schema validation, and target validation.
- Deterministic knowledge and skill reference merging.
- Optional overlay workspace support.
- Atomic finalized-history appends.
- Populated-history and missing negative validation tests.
- Bounded `NodeResult` and category-aware result validation.
- Deterministic Observe, Process, and Decide instruction assembly.
- Complete packaged `executor.md` system prompt.
- Combined executor-role and node-specific system-prompt construction for every fresh attempt.
- Native `/memory.md` loading for current working memory.
- Workspace-rooted virtual filesystem access with fail-closed permissions.
- Harness-profile removal of `execute` and the general-purpose `task` subagent.
- Fail-closed graph-and-overlay skill resolution from workspace `skills/`, configured from package defaults and optional per-binding source overrides.
- Unique checkpoint thread IDs and fresh agent construction for every attempt.
- Direct coordinator state reconstructed from the graph and finalized history.
- Sequential independent entry-path scheduling and deterministic category routing.
- Injectable agent attempts with missing-input, invalid-output, invocation-error, and retry controls.
- Graph-aware history validation for nodes, categories, attempts, routes, results, timestamps, and skill calls.
- Native SQLite checkpointing only inside Deep Agent attempts.
- Package-backed workspace reconstruction and audit-snapshot verification on resume.
- Exactly-once reconciliation for interrupted and already-finalized attempts.
- `validate`, `run`, `resume`, and `inspect` CLI commands with original-package reload and optional custom skill-source bindings.

## Phase 1: Graph and history contracts

### Work package 1.1: Complete graph validation tests

- Add invalid Observe, Process, and Decide routing-shape tests.
- Add invalid `on_missing_input`, `on_invalid_output`, `on_error`, and `max_attempts` tests.
- Confirm every failure exposes a stable code and JSON path.

Primary files:

- `src/executor/validation.py`
- `tests/executor/test_validation.py`

### Work package 1.2: Implement `PolicyGraph`

- Add `src/executor/graph.py`.
- Load one policy graph package root through `PolicyGraph.load()`.
- Resolve required `graph.json` and `memory.md` plus optional `overlay.json` inside the package.
- Retain the package root, validated graph, optional overlay, named source paths, and canonical graph hash for the object lifetime.
- Expose graph identity and node access through methods and properties without exposing mutable internal documents.
- Validate overlay schema, graph ID, graph hash, and node IDs during construction.
- Do not create or persist an effective graph.

Primary files:

- `src/executor/graph.py`
- `src/executor/validation.py`
- `src/executor/__init__.py`
- `tests/executor/test_graph.py`
- `tests/executor/test_overlay.py`

### Work package 1.3: Implement reference merging

- Resolve graph and overlay references through `PolicyGraph` methods.
- Preserve graph order followed by overlay-only additions.
- Collapse duplicates by their first-seen reference.
- Use the same function for knowledge references and skill bindings.
- Return new collections without modifying the source graph or overlay.

Primary files:

- `src/executor/graph.py`
- `src/executor/validation.py`
- `tests/executor/test_graph.py`
- `tests/executor/test_overlay.py`

### Work package 1.4: Implement `HistorySession`

- Add `src/executor/history.py`.
- Implement a workspace-owned `HistorySession`.
- Add `HistorySession.initialize()` for new execution history and `HistorySession.load()` for existing history.
- Load and validate `node-history.json` once per execution session.
- Bind history metadata to the execution ID and `PolicyGraph` identity.
- Keep the validated document in memory for the session lifetime.
- Copy and append only the new entry; do not reread or deep-copy the complete history for every append.
- Validate the complete updated document against the history schema.
- Write a temporary file in the same directory.
- Atomically replace `node-history.json`.
- Roll back the in-memory append and preserve the existing file if validation or writing fails before replacement.
- Limit this phase to schema, execution ID, and graph identity validation. Graph-aware attempt and routing validation remains Phase 3.

Primary files:

- `src/executor/history.py`
- `src/executor/__init__.py`
- `tests/executor/test_history.py`

### Work package 1.5: Implement the `ExecutionWorkspace` aggregate

- Use explicit initialization arguments and do not introduce `WorkspaceConfig` or `WorkspacePaths`.
- Make `ExecutionWorkspace` the execution aggregate containing execution identity, one root path, one separately loaded `PolicyGraph`, and one `HistorySession`.
- Derive executor-used guidance, memory, history, input, skill, and completion-marker paths from the workspace root.
- Implement `ExecutionWorkspace.initialize()` for new workspaces and `ExecutionWorkspace.load()` for existing workspaces and resume.
- Copy graph, optional overlay, and memory-template sources without reserialization under audit-only names.
- Create root working `memory.md` from the package template while substituting its execution-ID placeholder.
- Retain default package skills and optional per-binding custom source paths without copying skill content.
- Create the final execution directory directly without a temporary or staging workspace.
- Write `.complete` only after all workspace artifacts and history are created and validated.
- Retain incomplete workspaces on failure and report their exact locations.
- Make `load()` reject an absent or invalid marker. Audit snapshots remain human records and are never runtime inputs.
- Return a live `ExecutionWorkspace`, not independent paths and documents.

Primary files:

- `src/executor/workspace.py`
- `src/executor/__init__.py`
- `tests/executor/test_workspace.py`

### Phase 1 gate

Phase 1 is complete when:

- Valid graph and overlay fixtures pass.
- Unsupported topology and invalid controls return stable errors.
- Matching and mismatched overlay targets behave correctly.
- Knowledge and skill merges are deterministic and non-mutating.
- `PolicyGraph` loads once with or without an overlay and owns graph identity and merged bindings.
- `ExecutionWorkspace` initializes and loads with its graph and history session attached.
- Incomplete workspaces are retained for inspection and rejected by `load()`.
- No directory-level staging, rename, or cleanup occurs during initialization.
- Empty and populated history documents remain schema-valid.
- Multiple history appends reuse one in-memory session without rereading `node-history.json`.
- Failed history updates preserve the previous file.

Required checks:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\executor -q
.\.venv\Scripts\python.exe -m pytest -q
```

## Phase 2: Runtime agent contract

### Ordered work

1. Inspect the installed Deep Agents version and supported construction APIs.
2. Implement bounded `NodeResult` and category-aware result validation.
3. Implement deterministic Observe, Process, and Decide instruction assembly.
4. Complete the packaged `executor.md` role prompt.
5. Combine `/.agents/executor.md` with the node instruction and pass the result through `system_prompt=`.
6. Configure native memory loading for `/memory.md` only.
7. Root the native filesystem backend at the execution workspace.
8. Enforce read and write permissions with tests.
9. Remove `execute` and disable the general-purpose `task` subagent.
10. Resolve merged node skills to existing native skill directories and reject unresolved bindings before agent creation.
11. Assign a unique thread ID to every attempt.

Primary files:

- `src/executor/node.py`
- `src/executor/prompt.py`
- `src/executor/guidance/executor.md`
- `src/executor/agent/deepagent.py`
- `tests/executor/test_node.py`
- `tests/executor/test_prompt.py`
- `tests/executor/test_deepagent_config.py`

### Phase 2 gate

Phase 2 is complete when:

- All three node-category instruction snapshots pass review.
- `NodeResult` accepts only category-valid results.
- The custom system prompt contains the executor role prompt followed by the current node instruction.
- Only `/memory.md` loads through the native memory interface.
- Permission tests prove that only `memory.md` is writable.
- `execute` and `task` are absent.
- Retries construct a new attempt that reloads current memory.
- Ordinary tests make no live model calls.

## Phase 3: Direct execution coordinator

### Ordered work

1. Add a direct deterministic execution loop with coordinator-owned in-memory fields.
2. Add sequential entry scheduling and attempt numbering from `workspace.graph` and finalized history.
3. Invoke `NodeExecutor` directly for one complete attempt lifecycle.
4. Validate and finalize attempt results through `workspace.history`.
5. Apply deterministic routing for every node category through `workspace.graph`.
6. Apply missing-input, invalid-output, error, and attempt controls.
7. Add graph-aware history cross-validation.
8. Keep native SQLite checkpointing inside Deep Agent attempts only.
9. Reload the original policy graph package and reconstruct the complete `ExecutionWorkspace` before replaying finalized history on resume.
10. Record an unfinalized Deep Agent checkpoint exactly once as interrupted.

Primary files:

- `src/executor/runtime.py`
- `src/executor/history.py`
- `tests/executor/test_runtime.py`
- `tests/executor/test_resume.py`

### Phase 3 gate

Phase 3 is complete when:

- Independent entry paths execute in declared order.
- Observe, Process, and Decide nodes route deterministically.
- Business failure outcomes remain completed semantic attempts.
- Every graph control has deterministic coverage.
- Retry exhaustion produces the declared terminal status.
- Resume does not repeat finalized or interrupted work.
- SQLite contains only Deep Agent attempt threads and no custom checkpoint document exists.

## Phase 4: Paystub fixture and CLI

### Ordered work

1. Review the named graph, overlay, and graph-bound memory sources in the policy graph package.
2. Confirm package `memory.md` identifies `paystub_checks` and retains exactly one execution-ID placeholder.
3. Add representative execution inputs and optional Markdown knowledge outside the policy graph package.
4. Load the package as one `PolicyGraph` and initialize a paystub execution workspace from it.
5. Execute representative paths with a fake agent.
6. Produce graph-consistent finalized history with traceable evidence.
7. Verify missing resources follow graph controls.
8. Add `validate`, `run`, `resume`, and `inspect` commands.
9. Update stale design references to the current bundle paths.

Primary files:

- `fixtures/paystub/`
- `src/executor/cli.py`
- `src/executor/__main__.py`
- `tests/executor/test_cli.py`

### Phase 4 gate

Phase 4 is complete when:

- The paystub bundle initializes without manual runtime edits.
- Fixture execution produces schema-valid and graph-consistent history.
- Completed checks contain traceable evidence.
- Missing resources follow declared controls.
- All CLI commands pass deterministic tests.

## Phase 5: Opt-in live execution

### Ordered work

1. Use `config/agents.toml` for agent model selection and explicit environment-based credentials for live providers.
2. Mark live tests so ordinary pytest runs exclude them.
3. Select one bounded node with complete fixture evidence.
4. Run one live attempt in a fresh workspace.
5. Confirm the allowed capability boundary.
6. Validate the structured result and finalized history.
7. Record model, reasoning effort, versions, latency, and available usage metadata.
8. Consider a complete paystub run only after the representative node passes.

### Phase 5 gate

Phase 5 is complete when:

- One live attempt uses only allowed capabilities.
- Its result is category-valid and history-valid.
- The run is reproducible from recorded configuration and source versions.
- Failures, uncertainty, cost, and limitations are reported.

## Progress

| Phase | Status | Gate status |
| --- | --- | --- |
| Phase 1: Graph and history contracts | Complete | Passed |
| Phase 2: Runtime agent contract | Complete | Passed |
| Phase 3: Direct execution coordinator | Complete | Passed |
| Phase 4: Paystub fixture and CLI | In progress | Fixture integration pending |
| Phase 5: Opt-in live execution | Not started | Waiting for Phase 4 |
