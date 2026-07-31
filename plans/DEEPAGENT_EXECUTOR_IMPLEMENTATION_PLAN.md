# Deep Agents Executor Implementation Plan

## Purpose

This document defines the ordered implementation work for the Deep Agents graph executor.

The design documents define what the finished system must do:

1. [Graph contracts and execution workspace](deepagent_executor/design/01_GRAPH_AND_WORKSPACE.md)
2. [Deep Agent runtime and node instruction](deepagent_executor/design/02_DEEP_AGENT_RUNTIME.md)
3. [LangGraph workflow, controls, and history](deepagent_executor/design/03_WORKFLOW_AND_HISTORY.md)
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
- Phase 1 uses small deterministic graph, overlay, memory, and history fixtures. Phase 4 integrates the complete paystub bundle.
- Phase 2 constructs one isolated node attempt. Phase 3 owns traversal, retries, controls, and resume.
- Phase 4 adds the CLI after the deterministic runtime exists.

## Current status

Phase 1 is in progress.

Completed:

- Graph loading and JSON Schema validation.
- Stable graph validation issues.
- Entry-node, route-target, provenance, and segment validation.
- Reachability and cycle validation.
- Fan-out and fan-in rejection.
- Multiple independent entry-path validation.
- Canonical graph hashing.
- Workspace initialization.
- Graph-bound memory validation and execution-ID substitution.
- Empty node-history initialization and workspace validation.

Remaining:

- Overlay loading, schema validation, and target validation.
- Deterministic knowledge and skill reference merging.
- Optional overlay workspace support.
- Atomic finalized-history appends.
- Populated-history and missing negative validation tests.

## Phase 1: Graph and history contracts

### Work package 1.1: Complete graph validation tests

- Add invalid Observe, Process, and Decide routing-shape tests.
- Add invalid `on_missing_input`, `on_invalid_output`, `on_error`, and `max_attempts` tests.
- Confirm every failure exposes a stable code and JSON path.

Primary files:

- `src/policy_graph_executor/validation.py`
- `tests/policy_graph_executor/test_validation.py`

### Work package 1.2: Implement overlay validation

- Load an overlay as a UTF-8 JSON object.
- Validate it against `schema/overlay.schema.json`.
- Match its graph ID and graph hash to the runtime graph.
- Reject overlay node IDs that do not exist in the graph.
- Return stable validation issues.
- Do not create or persist an effective graph.

Primary files:

- `src/policy_graph_executor/validation.py`
- `src/policy_graph_executor/__init__.py`
- `tests/policy_graph_executor/test_overlay.py`

### Work package 1.3: Implement reference merging

- Add one merge function for objects identified by `ref`.
- Preserve graph order followed by overlay-only additions.
- Collapse duplicates by their first-seen reference.
- Use the same function for knowledge references and skill bindings.
- Return new collections without modifying the source graph or overlay.

Primary files:

- `src/policy_graph_executor/validation.py`
- `tests/policy_graph_executor/test_overlay.py`

### Work package 1.4: Add overlay workspace support

- Add an optional overlay source to `WorkspaceConfig`.
- Add the optional `overlay.json` destination to `WorkspacePaths`.
- Validate a supplied overlay before finalizing the workspace.
- Preserve overlay source bytes when copying.
- Omit `overlay.json` when no overlay is supplied.
- Preserve temporary-workspace cleanup on failure.

Primary files:

- `src/policy_graph_executor/workspace.py`
- `tests/policy_graph_executor/test_workspace.py`

### Work package 1.5: Implement atomic history appends

- Add `src/policy_graph_executor/history.py`.
- Load and validate the existing history.
- Build the complete updated document in memory.
- Validate the new entry and full document against the history schema.
- Write a temporary file in the same directory.
- Atomically replace `node-history.json`.
- Preserve the existing file if validation or writing fails before replacement.
- Limit this phase to schema and execution-identity validation.

Primary files:

- `src/policy_graph_executor/history.py`
- `src/policy_graph_executor/__init__.py`
- `tests/policy_graph_executor/test_history.py`

### Phase 1 gate

Phase 1 is complete when:

- Valid graph and overlay fixtures pass.
- Unsupported topology and invalid controls return stable errors.
- Matching and mismatched overlay targets behave correctly.
- Knowledge and skill merges are deterministic and non-mutating.
- Workspaces initialize with or without an overlay.
- Empty and populated history documents remain schema-valid.
- Failed history updates preserve the previous file.

Required checks:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\policy_graph_executor -q
.\.venv\Scripts\python.exe -m pytest -q
```

## Phase 2: Runtime agent contract

### Ordered work

1. Inspect the installed Deep Agents version and supported construction APIs.
2. Implement bounded `NodeResult` and category-aware result validation.
3. Implement deterministic Observe, Process, and Decide instruction assembly.
4. Complete the packaged runtime `AGENTS.md`.
5. Configure native memory loading for `/AGENTS.md` and `/memory.md`.
6. Root the native filesystem backend at the execution workspace.
7. Enforce read and write permissions with tests.
8. Remove `execute` and disable the general-purpose `task` subagent.
9. Resolve merged node skills to native skill directories.
10. Assign a unique thread ID to every attempt.

Primary files:

- `src/policy_graph_executor/models.py`
- `src/policy_graph_executor/prompt.py`
- `src/policy_graph_executor/agent/AGENTS.md`
- `src/policy_graph_executor/agent/deepagent.py`
- `tests/policy_graph_executor/test_models.py`
- `tests/policy_graph_executor/test_prompt.py`
- `tests/policy_graph_executor/test_deepagent_config.py`

### Phase 2 gate

Phase 2 is complete when:

- All three node-category instruction snapshots pass review.
- `NodeResult` accepts only category-valid results.
- Both required memory files load through the native interface.
- Permission tests prove that only `memory.md` is writable.
- `execute` and `task` are absent.
- Retries construct a new attempt that reloads current memory.
- Ordinary tests make no live model calls.

## Phase 3: LangGraph coordinator

### Ordered work

1. Add the typed execution state and sequential entry scheduling.
2. Add node selection and attempt preparation.
3. Invoke an injectable agent runner.
4. Validate and finalize attempt results.
5. Apply deterministic routing for every node category.
6. Apply missing-input, invalid-output, error, and attempt controls.
7. Add graph-aware history cross-validation.
8. Add the native SQLite checkpointer.
9. Reconcile checkpoints with finalized history on resume.
10. Record interrupted attempts exactly once.

Primary files:

- `src/policy_graph_executor/runtime.py`
- `src/policy_graph_executor/history.py`
- `tests/policy_graph_executor/test_runtime.py`
- `tests/policy_graph_executor/test_resume.py`

### Phase 3 gate

Phase 3 is complete when:

- Independent entry paths execute in declared order.
- Observe, Process, and Decide nodes route deterministically.
- Business failure outcomes remain completed semantic attempts.
- Every graph control has deterministic coverage.
- Retry exhaustion produces the declared terminal status.
- Resume does not repeat finalized or interrupted work.
- No custom checkpoint document exists.

## Phase 4: Paystub fixture and CLI

### Ordered work

1. Prepare the reviewed graph, overlay, and graph-bound memory bundle.
2. Replace the memory Graph ID placeholder with `paystub_checks`.
3. Add representative inputs and optional Markdown knowledge.
4. Initialize a paystub execution workspace from the bundle.
5. Execute representative paths with a fake agent.
6. Produce graph-consistent finalized history with traceable evidence.
7. Verify missing resources follow graph controls.
8. Add `validate`, `run`, `resume`, and `inspect` commands.
9. Update stale design references to the current bundle paths.

Primary files:

- `SOPstruct-adapter/adapted-input/`
- `src/policy_graph_executor/cli.py`
- `src/policy_graph_executor/__main__.py`
- `tests/policy_graph_executor/fixtures/`
- `tests/policy_graph_executor/test_cli.py`

### Phase 4 gate

Phase 4 is complete when:

- The paystub bundle initializes without manual runtime edits.
- Fixture execution produces schema-valid and graph-consistent history.
- Completed checks contain traceable evidence.
- Missing resources follow declared controls.
- All CLI commands pass deterministic tests.

## Phase 5: Opt-in live execution

### Ordered work

1. Add explicit environment-based live configuration.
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
| Phase 1: Graph and history contracts | In progress | Overlay and atomic history work remain |
| Phase 2: Runtime agent contract | Not started | Waiting for Phase 1 |
| Phase 3: LangGraph coordinator | Not started | Waiting for Phase 2 |
| Phase 4: Paystub fixture and CLI | Not started | Waiting for Phase 3 |
| Phase 5: Opt-in live execution | Not started | Waiting for Phase 4 |
