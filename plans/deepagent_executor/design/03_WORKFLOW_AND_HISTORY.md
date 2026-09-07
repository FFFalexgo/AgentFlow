# Subplan 3: Direct Execution, Controls, and History

## Scope

This subplan defines deterministic scheduling, routing, attempt controls, Deep Agent checkpoint inspection, resume behavior, and node-history writes.

## Coordinator ownership

The coordinator owns entry-path ordering, node eligibility, attempt numbering, Deep Agent invocation, result validation, graph controls, deterministic routing, node-history writes through `ExecutionWorkspace.history`, and final execution status. The Deep Agent executes only the current node and never performs graph traversal or retries.

The coordinator is a direct Python loop. It does not construct an outer LangGraph workflow. Deep Agent is the only LangGraph-based execution engine.

## Runtime state

`ExecutionCoordinator` keeps its current entry index, node ID, per-node attempt numbers, and terminal status as ordinary in-memory fields. These fields are not serialized or checkpointed.

`node-history.json` is the durable scheduling record. Resume reconstructs coordinator fields by replaying finalized history against `ExecutionWorkspace.graph`.

## Execution loop

The coordinator repeatedly:

1. identifies the current node;
2. assigns its next attempt number;
3. constructs `NodeExecutionSpec`;
4. invokes `NodeExecutor.run_attempt()` with a minimal fixed kickoff message;
5. validates the structured result;
6. appends one finalized entry through `workspace.history`; and
7. retries, selects the deterministic successor, advances to the next entry path, or returns a terminal status.

The public `run()` and `resume()` methods return only `completed`, `failed`, `blocked`, or `needs_review`. Detailed attempts and routes remain in node history.

## Multiple entry paths

Entry paths execute sequentially in the order listed by `entry_nodes`. When one entry path reaches a successful terminal route, the coordinator starts the next entry path. Fan-in validation guarantees that independent paths do not converge.

## Deterministic routing

For a completed Observe or Process node, the coordinator selects `node.next`. For a completed Decide node, it selects `node.branches[result.outcome].next`. The Deep Agent never returns a next-node ID. Overlay guidance, knowledge references, and skill names never participate in route selection.

A declared business outcome such as `failed` is a successful Decide result. It follows the corresponding graph branch and is not an operational executor failure.

## Missing input

When required information is unavailable, the Deep Agent returns a `NodeResult` whose `reason_codes` contains `missing_input`. It explains the missing prerequisite in `summary`, leaves `evidence_refs` empty, and omits `outcome`. The coordinator recognizes this signal before category validation and applies `on_missing_input`.

A `NodeExecutionSpecError` caused by an unavailable selected skill also applies `on_missing_input` without invoking the agent.

## Graph controls

The coordinator applies the current node controls exactly:

- `on_missing_input` selects `block`, `needs_review`, or `fail`;
- `on_invalid_output` selects `retry`, `needs_review`, or `fail`;
- `on_error` selects `retry`, `needs_review`, or `fail`; and
- `max_attempts` includes the first attempt.

A retry appends the failed attempt before invoking the same node with the next attempt number. Changes to `memory.md` remain available to the retry. Only a completed semantic attempt selects a graph route.

## Deep Agent checkpointing

`NodeExecutor` uses the official SQLite checkpointer at `audit/langgraph-checkpoints.sqlite`. Every attempt uses thread ID `<execution_id>:<node_id>:<attempt>`.

The database contains only Deep Agent state. There is no outer workflow thread, checkpointed coordinator state, or custom checkpoint document.

## Resume behavior

On resume:

1. reload the original policy graph package as `PolicyGraph`;
2. verify the complete workspace and its audit snapshots;
3. load and graph-validate finalized history once;
4. reconstruct coordinator fields from graph plus history;
5. return immediately when history establishes a terminal disposition;
6. inspect the expected Deep Agent attempt thread; and
7. continue the direct execution loop.

If the expected attempt thread has a checkpoint but no finalized history entry, the coordinator appends one `interrupted` failed attempt and applies `on_error`. The appended entry prevents later resumes from recording the interruption again.

If the process stopped before Deep Agent wrote its first checkpoint, there is no durable evidence that the invocation began. Resume runs the expected attempt number normally.

If history was appended before the process stopped, resume treats history as authoritative and does not repeat that attempt.

## History validation

Schema validation checks document shape and bounded fields. Graph-aware validation checks node existence, category, contiguous attempts, `max_attempts`, declared Decide outcomes, and deterministic routes. Resume additionally verifies that chronological history follows the expected sequential graph position and does not continue after a terminal attempt.

## Acceptance criteria

- Multiple entry paths execute in declared order.
- Observe, Process, and Decide nodes route deterministically.
- Business `failed` outcomes remain completed semantic results.
- Missing input, invalid output, invocation errors, and retry exhaustion follow graph controls.
- Node history validates after every finalized attempt.
- Resume reconstructs scheduling solely from graph plus history.
- An unfinalized Deep Agent checkpoint is recorded once as interrupted.
- Finalized attempts are never repeated.
- SQLite contains only Deep Agent attempt threads.
- No outer LangGraph workflow or custom checkpoint document exists.
