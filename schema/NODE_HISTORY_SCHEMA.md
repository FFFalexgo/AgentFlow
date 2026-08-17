# Policy Workflow Node History Schema

## Purpose

The node-history document is the executor-owned, append-only audit record for one execution of an approved policy graph. Schema version `1.3.0` moves detailed model-call telemetry to an optional JSONL file, adds the successful call count to aggregate usage, and adds provider to agent records.

Node history is separate from the per-run memory:

- Memory is working information that the node agent may read and write.
- Node history is an execution record that only the deterministic executor may write.

An executor may later expose node history to an agent through a read-only tool. That access policy belongs to the executor's shared guidance or runtime configuration, not the policy graph or this history file.

## Execution model

```text
graph node + memory
            |
            v
      node attempt
            |
            +--> agent reads/writes memory
            |
            +--> executor validates result and selects next nodes
            |
            v
 append one finalized history entry
            |
            +--> retry same node after a retryable failure
            |
            +--> execute selected next nodes after completion
```

Every attempt produces its own immutable entry. A later retry never replaces or edits an earlier failed entry.

## Root object

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `history_metadata` | object | yes | Pins the history to one execution and one exact graph |
| `hook_entries` | array | yes | Stores finalized pre-run and post-run hook attempts |
| `entries` | array | yes | Stores finalized node attempts in append order |

The root object is closed. Keys outside this contract are rejected.

## `history_metadata`

| Key | Meaning |
| --- | --- |
| `schema_version` | Version of the node-history schema |
| `execution_id` | Stable identifier for this graph execution |
| `graph_id` | Graph identity from `graph_metadata.graph_id` |
| `graph_version` | Graph version from `graph_metadata.graph_version` |
| `graph_hash` | SHA-256 digest pinning the exact executed graph |
| `created_at` | Time at which the history document was initialized |

The graph identity and hash allow every history entry to be checked against the exact executable contract that governed it.

## Lifecycle hook entries

`hook_entries` stores node-like attempts for the reserved `pre_run` and `post_run` lifecycle IDs. Each entry records `node_id`, the configured `hook_class`, attempt number, status, timestamps, a `HookResult` or null, optional agent and usage records, and errors. `HookResult.state_updates` carries optional dynamic values for executor-owned runtime state. A deterministic hook has null agent and usage records. A completed hook has a valid result and no errors; a failed hook has a null result and at least one error.

Hook entries do not contain graph category or routing fields because lifecycle hooks are declared by the human-owned overlay and do not participate in graph topology. Attempts for each lifecycle ID are contiguous from one and stop after the first completed attempt.

## Append-only entries

`entries` is one flat chronological array. The array order is the order in which the executor finalized and appended attempts. Timestamps retain the actual execution interval when nodes run concurrently.

Each entry contains:

| Key | Meaning |
| --- | --- |
| `node_id` | ID of the graph node that was attempted |
| `attempt` | One-based attempt number for this node |
| `category` | Node category copied from the graph |
| `status` | Final status of this attempt |
| `started_at` | Time execution of the attempt started |
| `completed_at` | Time the attempt was finalized |
| `result` | Valid semantic result, or `null` when no valid result was produced |
| `next_nodes` | Node IDs selected by deterministic routing |
| `agent_record` | Model and prompt/response provenance, or `null` when no agent was invoked |
| `usage` | Aggregate model calls, tool calls, tokens, and model latency |
| `errors` | Errors finalized with the attempt |

The pair `(node_id, attempt)` uniquely identifies one attempt within the history file.

## Retries

Attempt numbering starts at `1` independently for each node. When graph control permits a retry, the executor appends the failed attempt and then starts the same node with the next attempt number.

```text
check_ei_cap attempt 1 -> failed    -> next_nodes []
check_ei_cap attempt 2 -> completed -> next_nodes ["prepare_review_note"]
```

A failed or otherwise non-completed attempt never selects downstream nodes. Only a completed attempt may contain a non-empty `next_nodes` array.

The executor determines whether to retry from the node’s graph `control`, the attempt number, and the failure type. An error’s `retryable` value records whether another attempt is operationally appropriate; it does not override `control.max_attempts`.

If all allowed attempts fail, every attempt remains in history and no successful route is produced for that node.

The executor commits `state_updates` only after a result validates. Failed attempts do not modify runtime state; a retry receives the last successfully committed state.

## Attempt statuses

| Status | Meaning |
| --- | --- |
| `completed` | Produced a valid semantic result and completed deterministic routing |
| `failed` | Ended with an execution or validation failure |
| `blocked` | Could not run because required information or an execution condition was unavailable |
| `needs_review` | Requires human review before the workflow can continue |

A completed attempt requires a valid `result`, a non-null `agent_record`, and an empty `errors` array. A failed attempt requires at least one error. Every status other than `completed` requires an empty `next_nodes` array.

## Semantic result

The common result fields are:

| Key | Meaning |
| --- | --- |
| `summary` | Explanation of what the node observed, performed, or concluded |
| `outcome` | Decide-only branch key selected by the agent |
| `evidence_refs` | Evidence supporting the result |
| `reason_codes` | Optional normalized explanation codes |
| `state_updates` | Optional dynamic JSON key/value updates merged by the executor after validation |

Result fields are bounded as part of the persistence contract: `summary` is at most 10,000 characters, `outcome` and each reason code are at most 128 characters, each evidence reference is at most 2,048 characters, and the evidence-reference and reason-code arrays contain at most 50 items. `state_updates` contains at most 100 dynamic JSON values with simple dotted, dashed, or underscored keys. Outcomes and reason codes use the lowercase identifier format `^[a-z][a-z0-9_]*$`.

Completed category requirements are:

| Category | Result contract |
| --- | --- |
| Observe | Requires `summary` and at least one evidence reference; forbids `outcome` |
| Process | Requires `summary`; forbids `outcome` |
| Decide | Requires `summary`, `outcome`, and at least one evidence reference |

An invalid candidate response is not stored as a valid `result`. The executor records `result: null` and the validation failure in `errors`. A separately retained trace or raw response may provide deeper diagnostics without becoming part of this history contract.

## Deterministic routing

`next_nodes` records the executor’s routing result, not a value selected directly by the agent.

```text
Observe or Process -> graph.nodes[node_id].next
Decide             -> graph.nodes[node_id].branches[result.outcome].next
```

For a completed Decide attempt, `result.outcome` must equal a declared branch key. The executor copies the selected branch’s `next` array into `next_nodes`. For a completed Observe or Process attempt, it copies the node’s top-level `next` array.

An empty `next_nodes` array means that the completed path terminates. Arrays preserve the graph’s fan-out capability.

## Execution audit fields

### `agent_record`

| Key | Meaning |
| --- | --- |
| `provider` | Configured provider used for the attempt |
| `model` | Model used for the attempt |
| `reasoning_effort` | Reasoning setting used |

`agent_record` may be `null` when an attempt was blocked before an agent was invoked.

### Detailed model calls

Detailed recording is disabled by default. When enabled for `run` or `resume`, each successfully completed model call is appended to `model-calls.jsonl` with `node_id`, `attempt`, `call_index`, four token counts, and `model_latency_ms`. The file contains no execution ID, scope, hook class, identity, status, timestamp, response ID, or error. `call_index` starts at one within each attempt. Failed individual calls are omitted; the finalized node or hook failure remains authoritative in this history file.

`usage.model_call_count` is the number of successfully completed model calls. `usage.tool_call_counts` maps each tool name supplied by the runtime callback to the number of executions started during the attempt. Arguments, outputs, timestamps, and summaries are not retained.

### `errors`

Each error contains a stable code, human-readable message, timestamp, and `retryable` flag.

## Executor append procedure

For each attempt, the executor:

1. Determines the next attempt number for the node.
2. Executes the node agent.
3. Validates the semantic result and execution records.
4. Selects `next_nodes` only when the attempt completed successfully.
5. Appends one finalized entry.
6. If detailed tracing is enabled, appends buffered successful calls to `model-calls.jsonl`. A trace-write failure is reported but does not invalidate finalized history.
7. Either retries the same node, schedules the selected next nodes, or stops according to graph control.

The executor must append the finalized entry before starting a retry or scheduling downstream nodes.

## Validation responsibilities

The JSON Schema validates document shape, required fields, identifiers, the graph hash in history metadata, timestamps, status vocabulary, category result envelopes, and basic status invariants.

A deterministic graph-aware validator must also confirm:

1. History metadata matches the exact executed graph.
2. Every `node_id` exists and every copied `category` matches the graph.
3. Each `(node_id, attempt)` pair is unique.
4. Attempts for each node start at one, increase without gaps, and do not exceed `control.max_attempts`.
5. `started_at` is not later than `completed_at`.
6. Entries appear in executor append order.
7. Completed Observe and Process `next_nodes` equal the graph node’s `next`.
8. Completed Decide outcomes exist in `branches` and `next_nodes` equal the selected branch’s `next`.
9. Non-completed attempts have no routed next nodes.
10. Skill calls resolve to skills available to the graph node.

These checks connect the standalone history to graph semantics and execution order, which generic JSON Schema cannot fully express.
