# Policy Workflow Node History Schema

## Purpose

The node-history document is the executor-owned, append-only audit record for one execution of an approved policy graph. It captures finalized lifecycle hook attempts alongside graph node attempts, with full trajectory data inlined so that a single file records all agent behavior.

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
| `hook_entries` | array | yes | Stores finalized graph-hook and node-hook attempts; empty when no hook has run |
| `entries` | array | yes | Stores finalized node attempts in append order |
| `execution_graph_summary` | object | no | Aggregate statistics across the entire execution (written at finalize) |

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

`hook_entries` stores node-like attempts for the four hook phases `pre_run`, `post_run`, `pre_node`, and `post_node`. Each entry records `phase`, `node_id`, `node_attempt`, the configured `hook_class`, attempt number, status, timestamps, a `HookResult` or null, optional agent and usage records, errors, and a `trajectory` containing the full LLM conversation trace. A `HookResult` carries the same optional `memory` delta a node result does, so a hook cannot replace the memory document or drop a predefined variable. A hook that feeds a `no_llm` decide node returns a `HookResultWithDecision`, whose `decision` names the branch to take; a hook that feeds a `no_llm` node with an `output_schema` returns an instance of the model `build_hook_result_model()` builds from that schema, and the node loads its `structured_result`; every other hook leaves `structured_result` null.

`node_id` names the target graph node for `pre_node` and `post_node` entries and is null for graph hooks. `node_attempt` binds a `post_node` entry to the completed node attempt it reviewed and is null for graph hooks and `pre_node` entries.

Hook entries do not contain graph category or routing fields because hooks are declared by the human-owned overlay and do not participate in graph topology. A hook slot is identified by `(phase, node_id)`; attempts within a slot are contiguous from one and stop after the first completed attempt.

## Append-only entries

`entries` is one flat chronological array. The array order is the order in which the executor finalized and appended attempts. Timestamps retain the actual execution interval when nodes run concurrently.

Each entry contains:

| Key | Meaning | Presence |
| --- | --- | --- |
| `node_id` | ID of the graph node that was attempted | always |
| `attempt` | One-based attempt number for this node | always |
| `category` | Node category copied from the graph | always |
| `status` | Final status of this attempt | always |
| `started_at` | Time execution of the attempt started | always |
| `completed_at` | Time the attempt was finalized | always |
| `result` | Valid semantic result, or `null` when no valid result was produced | always |
| `next_nodes` | Node IDs selected by deterministic routing | always |
| `agent_record` | Model attribution (see [Agent record](#agent-record)), or `null` when no model was resolved | always |
| `errors` | Error records for failed/blocked/needs_review attempts | only on non-completed entries |
| `usage` | Aggregate token usage and latency across all turns in this node | only when tracking enabled |
| `trajectory` | Full LLM conversation trace with per-turn messages, tool calls, and token usage | only when tracking enabled |

The pair `(node_id, attempt)` uniquely identifies one attempt within the history file.

`result` is the agent's structured result serialized in full. A field the agent set to `null` stays `null`, and an optional field it omitted appears as `null`; list fields such as `evidence_refs` appear as `[]` when omitted.

## Agent record

Each node or hook attempt that resolved a model has one `agent_record`, independent of usage and trajectory tracking. It is the provider's `ModelMetadata` for the model used: `model_id`, `provider`, and `parameters`, plus `alias` and `region` when known. `alias` is omitted for an explicit `ModelSpec`, and `region` for providers without one. The record is `null` when no model was resolved, such as a `no_llm` node or a hook that never invokes an agent. The model stays fixed through all tool turns and retries of an attempt.

## Tracking configuration

Usage and trajectory recording can be independently enabled or disabled in `config/agents.toml`:

```toml
[tracking]
usage = true       # set to false to omit usage from entries
trajectory = true  # set to false to omit trajectory from entries
```

When a tracking field is disabled:
- The field is **omitted entirely** from node and hook entries (not set to `null`).
- The execution graph summary omits the corresponding aggregate fields (`total_usage` when usage is off; `total_turns`, `total_tool_invocations`, `tools_used` when trajectory is off).
- Error tracking is always recorded regardless of these settings — failed entries always contain an `errors` array.

Both default to `true`. If the `[tracking]` section is absent, all tracking is enabled.

## Error tracking

Non-completed entries always include an `errors` array with at least one error record:

| Key | Meaning |
| --- | --- |
| `code` | Error type: `interrupted`, `broken_workspace`, `missing_input`, `invocation_error`, `invalid_output` for graph nodes, or `hook_error` for lifecycle hooks |
| `message` | Human-readable description of what went wrong |
| `at` | ISO timestamp of when the error occurred |
| `retryable` | Whether this error permits a retry attempt |

Error tracking is independent of trajectory tracking. Even when trajectory is disabled, the `errors` field provides structured context about why a node failed.

## Trajectory

Each entry (node or hook) contains an inlined `trajectory` with the full LLM conversation trace. The trajectory is structured as an ordered list of turns, where each turn represents one LLM request→response cycle.

### Turn structure

| Key | Meaning |
| --- | --- |
| `turn_index` | 0-based position of this turn within the entry |
| `request_message` | The message that triggered this LLM call (human or tool result) |
| `response_message` | The model's response |
| `tool_invocations` | Tools called by the model and their results |
| `usage` | Per-turn token counts and latency |

### Tool invocations

Each tool invocation pairs an AI message's `tool_calls` entry with the subsequent tool result message:

| Key | Meaning |
| --- | --- |
| `tool_call_id` | Unique ID linking call to result |
| `tool_name` | Name of the tool (e.g., `read_file`, `NodeResult`) |
| `arguments` | What the model passed to the tool |
| `status` | `"success"` or `"error"` |
| `result` | The tool's text output |

### Per-turn usage

| Key | Meaning |
| --- | --- |
| `input_tokens` | Tokens sent to model this turn |
| `output_tokens` | Tokens generated this turn |
| `total_tokens` | input + output |
| `cache_read_tokens` | Tokens served from prompt cache |
| `cache_write_tokens` | Tokens written to prompt cache |
| `model_latency_ms` | Server-side generation time |

### Relationship between `entry.usage` and per-turn usage

For the shared fields (`input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `model_latency_ms`):

```
entry.usage.X == sum(turn.usage.X for turn in entry.trajectory.turns)
```

Both read the provider-owned `response_metadata["model_usage"]` record: the model handle's recorder accumulates the totals, and per-turn usage reads each call's record. Terminal-error usage can add to the aggregate without a turn.

The one exception: `entry.usage.call_latency_ms` is unique to the entry-level aggregate. It measures client-side wall-clock time around each LLM call, which includes network round-trip and queuing. This is not available per-turn because it is measured externally by the callback handler.

## Execution graph summary

`execution_graph_summary` is computed at finalize time from all node entries and hook entries. It provides aggregate statistics for the entire execution.

| Key | Meaning | Presence |
| --- | --- | --- |
| `total_nodes` | Total node entries including retries | always |
| `total_hooks` | Total hook entries (all phases) | always |
| `total_elapsed_ms` | Wall-clock from earliest start to latest completion | always |
| `nodes_by_status` | Breakdown: completed/failed/blocked/needs_review (nodes only) | always |
| `total_usage` | Aggregate token usage and latency for the entire execution | only when usage tracking enabled |
| `total_turns` | Total LLM calls across all nodes and hooks | only when trajectory tracking enabled |
| `total_tool_invocations` | Total tool calls across all turns | only when trajectory tracking enabled |
| `tools_used` | Deduplicated list of all tool names invoked | only when trajectory tracking enabled |

## Retries

Attempt numbering starts at `1` independently for each node. When graph control permits a retry, the executor appends the failed attempt and then starts the same node with the next attempt number.

```text
check_ei_cap attempt 1 -> failed    -> next_nodes []
check_ei_cap attempt 2 -> completed -> next_nodes ["prepare_review_note"]
```

A failed or otherwise non-completed attempt never selects downstream nodes. Only a completed attempt may contain a non-empty `next_nodes` array.

The executor determines whether to retry from the node's graph `control`, the attempt number, and the failure type.

If all allowed attempts fail, every attempt remains in history and no successful route is produced for that node.

Memory changes ride on the structured result rather than a direct write; a failed attempt's memory delta is not rolled back, so a retry receives the current memory left by the previous attempt.

## Attempt statuses

| Status | Meaning |
| --- | --- |
| `completed` | Produced a valid semantic result and completed deterministic routing |
| `failed` | Ended with an execution or validation failure |
| `blocked` | Could not run because required information or an execution condition was unavailable |
| `needs_review` | Requires human review before the workflow can continue |

A completed attempt requires a valid `result` and a non-null `agent_record`. When trajectory tracking is enabled, it also contains a populated `trajectory`. Every status other than `completed` requires an empty `next_nodes` array and an `errors` array describing the failure.

## Semantic result

The common result fields are:

| Key | Meaning |
| --- | --- |
| `decision` | Decide-only branch key selected by the agent |
| `evidence_refs` | Evidence supporting the result |
| `reason_codes` | Optional normalized explanation codes |
| `memory` | Optional execution-memory delta the executor applied, or null when memory was left unchanged |

Result fields are bounded as part of the persistence contract: `decision` and each reason code are at most 128 characters, each evidence reference is at most 2,048 characters, and the evidence-reference and reason-code arrays contain at most 50 items. Outcomes and reason codes use the lowercase identifier format `^[a-z][a-z0-9_]*$`.

`memory` carries only the changes this attempt requested, never a copy of the complete memory file. It holds `predefined_values` for existing predefined variables, `working_variables` for new or updated working variables, each with a `definition` of at most 500 characters, an optional `scope` of at most 200 characters, and a `scope_kind` of `Execution`, `Document`, or `Subject`, and a `type` of `dict`, `list`, `str`, `int`, `float`, or `bool` (optional in the schema so histories recorded before it existed stay valid, required by the executor on every new variable), and `append_notes` for free-form prose that is added to the existing notes rather than replacing them. Variable names use the identifier format `^[a-z][a-z0-9_]*$`. The executor validates and persists the delta against the fixed memory schema, so recording a value costs no additional model call; a rejected delta fails the attempt as `invalid_output`.

Completed category requirements are:

| Category | Result contract |
| --- | --- |
| Observe | Requires at least one evidence reference; forbids `decision` |
| Process | Forbids `decision` |
| Decide | Requires `decision` and at least one evidence reference |

An invalid candidate response is not stored as a valid `result`. The executor records `result: null` and the validation failure in the trajectory. A separately retained trace or raw response may provide deeper diagnostics without becoming part of this history contract.

## Deterministic routing

`next_nodes` records the executor's routing result, not a value selected directly by the agent.

```text
Observe or Process -> graph.nodes[node_id].next
Decide             -> graph.nodes[node_id].branches[result.decision].next
```

For a completed Decide attempt, `result.decision` must equal a declared branch key. The executor copies the selected branch's `next` array into `next_nodes`. For a completed Observe or Process attempt, it copies the node's top-level `next` array.

An empty `next_nodes` array means that the completed path terminates. Arrays preserve the graph's fan-out capability.

## Execution audit fields

### `agent_record`

| Key | Meaning |
| --- | --- |
| `model_id` | Model used for the attempt |
| `provider` | Provider kind that served the model |
| `alias` | Configured alias of the model; omitted for an explicit `ModelSpec` |
| `parameters` | Non-secret model settings, including any `reasoning_effort` |
| `region` | Effective region when the provider has one; otherwise omitted |

`agent_record` may be `null` when an attempt was blocked before an agent was invoked.

## Executor append procedure

For each attempt, the executor:

1. Determines the next attempt number for the node.
2. Executes the node agent.
3. Validates the semantic result and execution records.
4. Selects `next_nodes` only when the attempt completed successfully.
5. Appends one finalized entry with inlined trajectory.
6. Either retries the same node, schedules the selected next nodes, or stops according to graph control.

The executor must append the finalized entry before starting a retry or scheduling downstream nodes.

## Implementation notes

All fields are populated deterministically by Python code — no LLM involvement:

1. **Trajectory:** After the agent completes, parse `raw["messages"]` (already in-memory) into turns by grouping messages around AI message indices.
2. **Execution graph summary:** After all nodes complete, iterate `entries[]` + `hook_entries[]` to compute totals.
3. **Raw audit backup:** A copy of raw messages is also written to `audit/trajectories/<node_id>-<attempt>.json` for independent audit.

## Validation responsibilities

The JSON Schema validates document shape, required fields, identifiers, the graph hash in history metadata, timestamps, status vocabulary, category result envelopes, and basic status invariants.

A deterministic graph-aware validator must also confirm:

1. History metadata matches the exact executed graph.
2. Every `node_id` exists and every copied `category` matches the graph.
3. Each `(node_id, attempt)` pair is unique.
4. Attempts for each node start at one, increase without gaps, and do not exceed `control.max_attempts`.
5. `started_at` is not later than `completed_at`.
6. Entries appear in executor append order.
7. Completed Observe and Process `next_nodes` equal the graph node's `next`.
8. Completed Decide outcomes exist in `branches` and `next_nodes` equal the selected branch's `next`.
9. Non-completed attempts have no routed next nodes.

These checks connect the standalone history to graph semantics and execution order, which generic JSON Schema cannot fully express.
