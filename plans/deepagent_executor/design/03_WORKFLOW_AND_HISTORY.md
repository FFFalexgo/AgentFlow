# Subplan 3: LangGraph Workflow, Controls, and History

## Scope

This subplan defines deterministic scheduling, routing, attempt controls, checkpointing, resume behavior, and node-history writes.

## Coordinator ownership

The coordinator owns:

- entry-path ordering;
- node eligibility;
- attempt numbering;
- node instruction assembly;
- Deep Agent invocation;
- result validation;
- graph controls;
- deterministic routing;
- node-history writes through `ExecutionWorkspace.history`;
- checkpointed workflow state; and
- final execution status.

The Deep Agent never performs these transitions.

The coordinator is the control-flow owner. It is not the persistence aggregate. One live `ExecutionWorkspace` owns the graph, history session, canonical paths, memory, and inputs for the run.

## LangGraph execution state

Use a small typed state:

```python
class ExecutionState(TypedDict):
    execution_id: str
    entry_index: int
    current_node_id: str | None
    attempts: dict[str, int]
    status: str
```

The graph and node history remain files owned by the execution workspace. Workflow state contains only serializable scheduling data needed to resume.

The optional overlay also remains an external workspace file. It never changes scheduling state or graph routing.

`PolicyGraph`, `ExecutionWorkspace`, and `HistorySession` never become checkpointed state values.

## LangGraph runtime context

Pass the live workspace through LangGraph's run-scoped context:

```python
@dataclass
class ExecutorContext:
    workspace: ExecutionWorkspace
```

Construct the workflow with separate state and context schemas:

```python
workflow = StateGraph(
    state_schema=ExecutionState,
    context_schema=ExecutorContext,
)
```

Coordinator nodes receive the small checkpointed state and access execution resources through `runtime.context.workspace`.

The context reference remains stable for one invocation, while the workspace-owned memory and history may change through their defined interfaces. LangGraph does not checkpoint the workspace object. On resume, the caller reconstructs `ExecutionWorkspace` from durable files and supplies a new `ExecutorContext` alongside the resumed LangGraph thread.

## Workflow

The outer LangGraph workflow has five deterministic steps:

1. `select_node` chooses the current entry node or routed successor using `workspace.graph`.
2. `prepare_attempt` increments the attempt, resolves graph and overlay guidance, knowledge, and skills through `workspace.graph`, and assembles the current-node message.
3. `execute_attempt` invokes the Deep Agent with a unique attempt thread ID.
4. `finalize_attempt` validates the result, appends through `workspace.history`, and applies controls.
5. `route` chooses a retry, successor, next entry path, or terminal execution status.

## Multiple entry paths

Entry paths execute sequentially in the order listed by `entry_nodes`.

When one entry path reaches its terminal route, the coordinator starts the next entry path. Fan-in validation guarantees that independent paths do not converge.

## Deterministic routing

For a completed Observe or Process node:

```text
next_node = node.next[0] if node.next else none
```

For a completed Decide node:

```text
next_nodes = node.branches[result.outcome].next
next_node = next_nodes[0] if next_nodes else none
```

The Deep Agent returns an outcome for Decide nodes but never returns a next-node ID.

Overlay guidance and bindings never participate in route selection. Routing always uses the graph.

## Attempt outcomes

A declared business outcome such as `passed` or `failed` is a successful Decide result. A branch named `failed` is not an operational executor failure.

Operational conditions include:

- missing required input;
- unavailable knowledge required by the current node;
- unavailable skill required by the current node;
- invalid structured response;
- undeclared Decide outcome;
- Deep Agent invocation failure;
- filesystem tool failure; and
- interrupted execution.

Operational conditions do not select business branches.

## Graph controls

Apply the current node controls exactly:

- `on_missing_input` selects `block`, `skip`, `needs_review`, or `fail`;
- `on_invalid_output` selects `retry`, `needs_review`, or `fail`;
- `on_error` selects `retry`, `needs_review`, or `fail`; and
- `max_attempts` includes the first attempt.

When retry is selected and an attempt remains:

1. finalize and append the failed attempt;
2. increment the attempt count;
3. preserve the current `memory.md`; and
4. invoke a new isolated Deep Agent attempt.

Only a completed semantic attempt selects a graph route.

## Native checkpointing

Use the LangGraph `checkpointer=` interface for durable workflow state. For local durable execution, use the official SQLite checkpointer package.

The outer workflow and Deep Agent runner use distinct thread IDs or namespaces within the checkpointer.

The executor does not define a checkpoint JSON schema or write `checkpoint.json`.

## Resume behavior

On resume:

1. reconstruct `ExecutionWorkspace` from its durable workspace files;
2. load `node-history.json` once into its `HistorySession`;
3. load the latest LangGraph workflow checkpoint;
4. pass the reconstructed workspace through a new `ExecutorContext`;
5. compare the checkpointed attempt position with finalized in-memory history;
6. do not repeat a finalized attempt;
7. treat an invocation that started but did not finalize as interrupted;
8. append the interrupted attempt when it is not already present;
9. apply `on_error` and remaining-attempt rules; and
10. continue from the deterministic resulting state.

`memory.md` is not rolled back.

## Node-history initialization

`HistorySession.initialize()` creates `node-history.json` and retains the resulting document in memory with:

- schema version;
- execution ID;
- graph ID;
- graph version;
- graph hash; and
- creation time.

## Atomic history writes

For every finalized attempt:

1. copy and append the complete entry to the session's in-memory document;
2. validate the full updated history document;
3. write the updated document to a temporary file in the same directory; and
4. atomically replace `node-history.json`.

The history file is loaded once per `HistorySession`, not once per append. The session does not deep-copy the complete document for an append. If validation or writing fails before replacement, it removes the appended in-memory entry and leaves the existing history file unchanged.

## History cross-validation

Validate that:

- every recorded node exists in `workspace.graph`;
- the recorded category matches the graph node;
- attempt numbers start at one and have no gaps;
- attempts do not exceed `max_attempts`;
- completed results satisfy their node category;
- Decide outcomes exist in the node branches;
- `next_nodes` equals the deterministic route;
- non-completed attempts have no routed next nodes; and
- skill and tool call records satisfy the history schema.

## Acceptance criteria

- Multiple entry paths execute in declared order.
- Observe, Process, and Decide nodes route deterministically.
- Business `failed` outcomes remain successful semantic results.
- Missing input, invalid output, and invocation errors follow graph controls.
- Retry exhaustion produces the correct terminal status.
- Node history validates after every finalized attempt.
- One `HistorySession` is reused for every append in an execution invocation.
- Overlay guidance and bindings do not change routing or controls.
- Resume does not repeat finalized work.
- Interrupted attempts are recorded once.
- Checkpointed state does not contain `ExecutionWorkspace`, `PolicyGraph`, or `HistorySession`.
- No custom checkpoint document exists.
