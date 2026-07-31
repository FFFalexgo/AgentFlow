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
- node-history writes;
- checkpointed workflow state; and
- final execution status.

The Deep Agent never performs these transitions.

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

The graph and node history remain files in the execution workspace. Workflow state contains only scheduling data needed to resume.

The optional overlay also remains an external workspace file. It never changes scheduling state or graph routing.

## Workflow

The outer LangGraph workflow has five deterministic steps:

1. `select_node` chooses the current entry node or routed successor.
2. `prepare_attempt` increments the attempt, resolves graph and overlay guidance, knowledge, and skills for the current node, and assembles the current-node message.
3. `execute_attempt` invokes the Deep Agent with a unique attempt thread ID.
4. `finalize_attempt` validates the result, appends node history, and applies controls.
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

1. load the latest LangGraph workflow checkpoint;
2. compare the checkpointed attempt position with finalized node history;
3. do not repeat a finalized attempt;
4. treat an invocation that started but did not finalize as interrupted;
5. append the interrupted attempt when it is not already present;
6. apply `on_error` and remaining-attempt rules; and
7. continue from the deterministic resulting state.

`memory.md` is not rolled back.

## Node-history initialization

Initialize `node-history.json` with:

- schema version;
- execution ID;
- graph ID;
- graph version;
- graph hash; and
- creation time.

## Atomic history writes

For every finalized attempt:

1. construct the complete entry in memory;
2. validate the entry and full history document;
3. write the updated document to a temporary file in the same directory; and
4. atomically replace `node-history.json`.

The existing history remains unchanged if validation or writing fails before replacement.

## History cross-validation

Validate that:

- every recorded node exists in `graph.json`;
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
- Overlay guidance and bindings do not change routing or controls.
- Resume does not repeat finalized work.
- Interrupted attempts are recorded once.
- No custom checkpoint document exists.
