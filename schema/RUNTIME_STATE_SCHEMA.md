# Policy Workflow Runtime-State Schema

## Purpose

The runtime-state document is the mutable record of one policy-graph
execution. It has three responsibilities:

- retain the current case-working values used by graph nodes;
- retain the completed history of each node; and
- expose the current execution status and overall policy disposition.

It also provides the audit information needed to reconstruct what a node read,
what result it produced, which state values it wrote, and which skills or tools
it actually used.

## Relationship to the graph

The graph defines the execution contract. The runtime document stores what
happened under that contract.

| Graph | Runtime state |
| --- | --- |
| Defines state-key scope, type, and write policy | Stores concrete `state_values` |
| Defines node reads and writes | Stores resolved inputs and committed outputs |
| Defines node category and result requirement | Stores the produced node `result` |
| Defines available and required skills | Stores actual `skill_calls` |
| Defines Decide outcomes and route dispositions | Stores the selected outcome and aggregated `disposition` |

`runtime_metadata.graph_id`, `graph_version`, and `graph_hash` pin the runtime
document to the exact graph used for execution. A graph-aware validator uses
that graph to validate state values, node records, result outcomes, and routing.

## Root object

```json
{
  "runtime_metadata": {},
  "state_values": {},
  "node_history": {}
}
```

| Key | Type | Required | Design role |
| --- | --- | --- | --- |
| `runtime_metadata` | object | yes | Identifies the graph and records overall execution status and policy disposition |
| `state_values` | map | yes | Stores current typed working values, keyed by graph state key |
| `node_history` | map | yes | Stores finalized node attempts, keyed by graph node ID |

The root object is closed. Unsupported keys are rejected.

`state_values` and `node_history` are separate namespaces. A state value is
reusable typed data. A node-history entry is an execution record containing the
node’s semantic result and audit information.

## `runtime_metadata`

```json
{
  "schema_version": "1.0.0",
  "graph_id": "paystub_ei_validation",
  "graph_version": "1.0.0",
  "graph_hash": "sha256:...",
  "created_at": "2026-07-27T20:30:00Z",
  "status": "completed",
  "disposition": "suspicious"
}
```

| Key | Meaning and use |
| --- | --- |
| `schema_version` | Version of the runtime-state JSON Schema |
| `graph_id` | Must equal `graph.graph_metadata.graph_id` |
| `graph_version` | Must equal the graph version being executed |
| `graph_hash` | SHA-256 digest of the complete graph used for execution |
| `created_at` | Time at which this runtime document was initialized |
| `status` | Operational progress of the workflow |
| `disposition` | Current overall policy classification produced under the graph’s disposition policy |

### Status

`status` answers: **what is happening operationally?**

| Value | Meaning |
| --- | --- |
| `initialized` | Runtime state exists, but node execution has not started |
| `running` | Graph execution is in progress |
| `completed` | Execution reached a valid terminal path |
| `blocked` | Execution cannot continue because a required condition or input is unavailable |
| `needs_review` | Human review is required before continuation or finalization |
| `failed` | Execution ended because of an unrecoverable error |

### Disposition

`disposition` answers a different question: **what is the current policy
classification of the evaluated material?**

Its value must come from `graph.disposition_policy.levels`. For example, a
policy may declare:

```json
{
  "levels": [
    "clear",
    "suspicious",
    "suspicious_or_reject",
    "reject"
  ],
  "default": "clear",
  "aggregation": "max_severity"
}
```

The runtime initializes `disposition` to the graph’s `default`. When a completed
Decide node returns an outcome, the executor follows the matching route. If
that route declares a disposition, it contributes that value to the overall
classification. The executor then combines the contribution with the current
classification using `graph.disposition_policy.aggregation`.

For `max_severity`, later entries in `levels` are more severe. For example:

```text
current disposition: clear
selected route contribution: suspicious
new disposition: suspicious
```

A later `clear` contribution would not lower that result. Other aggregation
modes follow the rule declared by the graph.

`status` and `disposition` are independent. A workflow may be:

- `running` with disposition `suspicious`;
- `completed` with disposition `clear`; or
- `needs_review` with disposition `suspicious_or_reject`.

## `state_values`

`state_values` is the canonical case-working state. It is keyed first by graph
state key and then by the identifier of the scope value to which the data
belongs.

```json
{
  "state_values": {
    "ytd_ei": {
      "scope": "document",
      "by_scope": {
        "document_17": {
          "current": 1123.45,
          "write_history": []
        }
      }
    }
  }
}
```

This structure allows one state key to hold separate values for different
documents, subjects, or other graph-declared scopes without maintaining a
separate scope registry.

For example:

```json
{
  "ytd_ei": {
    "scope": "document",
    "by_scope": {
      "document_17": {
        "current": 1123.45,
        "write_history": []
      },
      "document_18": {
        "current": 760.10,
        "write_history": []
      }
    }
  }
}
```

Both values belong to the singular graph scope `document`. The keys
`document_17` and `document_18` identify the concrete documents.

### Runtime state-key fields

| Key | Meaning and use |
| --- | --- |
| `scope` | Repeats the state key’s graph-declared scope for inspection and cross-validation |
| `by_scope` | Stores one state cell for each concrete scope identifier |

The graph remains authoritative for:

- whether the state key may be supplied as initial input;
- its write policy;
- inline or handle storage;
- and its JSON value schema.

### State cell

Each `by_scope` value contains:

| Key | Meaning and use |
| --- | --- |
| `current` | Value returned by a normal current-state read |
| `write_history` | Ordered list of accepted writes that produced the current state |

Array order is the write order. No separate sequence number is needed.

The graph write policy determines how `current` relates to the history:

| Write mode | `current` | `write_history` |
| --- | --- | --- |
| `once_per_scope` | The only accepted value | Contains one write |
| `versioned` | Value from the last accepted write | Contains each accepted version in order |
| `append` | Ordered collection of appended values | Contains one record per appended value |
| `append_unique` | Ordered collection with duplicates rejected | Contains one record per accepted unique value |

For append modes, each history record contains the individual appended value,
while `current` contains the assembled collection.

## State-write record

A state-write record answers four audit questions:

1. What value was accepted?
2. Was it an initial input or produced by a node?
3. When was it accepted?
4. What evidence supports it?

```json
{
  "source": {
    "type": "node",
    "node_id": "extract_fields",
    "attempt": 1
  },
  "value": 1123.45,
  "written_at": "2026-07-27T20:31:12Z",
  "evidence_refs": [
    "document://artifact_paystub_17#page=2&region=ytd_ei"
  ]
}
```

| Key | Meaning and use |
| --- | --- |
| `source` | Says whether the write came from initial input or a graph node |
| `value` | Exact value accepted by the state store |
| `written_at` | Commit timestamp |
| `evidence_refs` | Documents, state, node results, or reference material supporting the value |

### Initial input

A value supplied before node execution uses:

```json
{
  "source": {
    "type": "initial_input"
  }
}
```

The state key must declare `seeded: true` in the graph. Any source document or
record belongs in `evidence_refs`.

### Node-produced value

A node write uses:

```json
{
  "source": {
    "type": "node",
    "node_id": "extract_fields",
    "attempt": 1
  }
}
```

`node_id` identifies the producing node. `attempt` is the node’s retry number
for the same scope context. This is sufficient to locate the producing attempt
without assigning another identifier to the history entry.

## `node_history`

`node_history` is keyed by graph node ID. Each value is an append-only array of
finalized attempts:

```json
{
  "node_history": {
    "extract_fields": [
      {
        "attempt": 1,
        "status": "completed",
        "...": "..."
      }
    ]
  }
}
```

The array order is the node’s history order. A separate history-entry number is
not needed.

### Scope context and attempt

| Key | Meaning and use |
| --- | --- |
| `scope_context` | Maps active graph scope names to the identifiers used for this execution |
| `attempt` | One-based retry number for this node under that scope context |

Example:

```json
{
  "scope_context": {
    "run": "current",
    "subject": "subject_01",
    "document": "document_17"
  },
  "attempt": 1
}
```

`scope_context` is stored directly on the node record. It tells the executor
which scoped state values belong to this attempt; it is not a reference to
another runtime object.

For each node and scope context, attempts start at one and increase only when
the node is retried. They must not exceed the graph node’s
`control.max_attempts`.

### Node-history entry fields

| Key | Meaning and use |
| --- | --- |
| `scope_context` | Scope identifiers active for this attempt |
| `attempt` | Retry number |
| `category` | Must equal the node’s graph category |
| `status` | Final status of this attempt |
| `started_at` | Execution start time |
| `completed_at` | Finalization time |
| `inputs` | Exact state and node-result snapshots supplied to the node |
| `result` | Semantic result produced by the node, or `null` if none was produced |
| `state_outputs` | Typed state values committed by this attempt |
| `agent_record` | Actual model and prompt/response hashes |
| `skill_calls` | Skills actually used |
| `tool_calls` | Tools actually called |
| `errors` | Errors produced during the attempt |
| `approvals` | Human approval records associated with the attempt |

Final attempt statuses are:

| Status | Meaning |
| --- | --- |
| `completed` | Produced a valid result and committed valid state outputs |
| `failed` | Ended with an unrecoverable execution error |
| `blocked` | Could not run because required conditions or inputs were unavailable |
| `skipped` | Was deliberately not executed under graph control behavior |
| `needs_review` | Requires human review |

Only completed attempts may commit `state_outputs`. A failed attempt contains
at least one error.

## `inputs`

`inputs` records the exact information supplied to the node:

```json
{
  "inputs": {
    "state_values": {},
    "node_history": {}
  }
}
```

The two namespaces correspond directly to the graph node’s
`reads.state_values` and `reads.node_history`.

### State-value inputs

Each state read alias contains:

| Key | Meaning and use |
| --- | --- |
| `state_key` | Graph state key selected by the read binding |
| `values` | Exact state snapshots supplied to the node |

Each item in `values` contains:

| Key | Meaning and use |
| --- | --- |
| `scope_id` | Concrete scope identifier from `state_values[state_key].by_scope` |
| `value` | Exact value snapshot supplied to the agent |

An optional unresolved read may have an empty `values` array. Storing the
snapshot makes the attempt auditable even if a versioned state key changes
later.

### Node-history inputs

Each node-history read alias contains:

| Key | Meaning and use |
| --- | --- |
| `node_id` | Graph node whose history was read |
| `entries` | Exact selected history snapshots supplied to the node |

Each selected entry contains:

| Key | Meaning and use |
| --- | --- |
| `attempt` | Retry number of the selected source attempt |
| `status` | Final status of that attempt |
| `completed_at` | Time the source attempt completed |
| `result` | The source node’s semantic result |

The runtime stores the selected result directly. A downstream node does not
receive an internal history pointer and does not need a second dereferencing
step.

For `latest_successful`, `entries` normally contains one completed result. For
`latest`, it contains the newest entry even if its result is `null`. For `all`,
it contains the selected entries in their original history order.

## `result`

`result` is the node’s semantic output. It is distinct from typed state values.

Common fields:

| Key | Meaning and use |
| --- | --- |
| `summary` | Free-form account of what the node observed, processed, or concluded |
| `outcome` | Decide-only result used to select the next route |
| `evidence_refs` | Evidence supporting the result |
| `reason_codes` | Optional normalized explanation codes |

Category behavior:

| Category | Required result behavior |
| --- | --- |
| Observe | Summary and at least one evidence reference |
| Process | Summary; evidence and reason codes are optional |
| Decide | Declared outcome, summary, and at least one evidence reference |

A completed Decide `outcome` must match one key in the node’s graph `next`
object. That route determines downstream nodes and may contribute a
disposition.

Downstream nodes read the result through `reads.node_history`.

## `state_outputs`

`state_outputs` is keyed by graph write alias:

```json
{
  "state_outputs": {
    "ytd_ei": {
      "state_key": "ytd_ei",
      "scope_id": "document_17",
      "value": 1123.45
    }
  }
}
```

| Key | Meaning and use |
| --- | --- |
| `state_key` | Target graph state key |
| `scope_id` | Concrete scope identifier receiving the value |
| `value` | Exact committed value |

The executor validates the whole output bundle before committing it:

1. Every required graph write alias is present.
2. No undeclared alias is present.
3. Each alias targets the declared state key.
4. The scope identifier is compatible with that state key’s declared scope.
5. The value satisfies the state key’s JSON schema.
6. The write satisfies the state key’s write policy.

All valid outputs commit together. If any output is invalid, none commit.

A result-only node uses:

```json
{
  "state_outputs": {}
}
```

## Execution audit fields

### `agent_record`

| Key | Meaning and use |
| --- | --- |
| `model` | Model used for this attempt |
| `reasoning_effort` | Reasoning setting used |
| `prompt_hash` | Hash of the complete resolved prompt |
| `response_hash` | Hash of the raw model response |

`agent_record` may be `null` if the attempt was blocked or skipped before the
agent was invoked.

### `skill_calls`

Each skill-call record contains:

| Key | Meaning and use |
| --- | --- |
| `ref` | Skill reference |
| `digest` | Digest of the exact skill content |
| `status` | `completed` or `failed` |
| `started_at` | Start time |
| `completed_at` | Completion time |
| `summary` | How the skill was applied |

The graph declares available and required skills. Runtime history records only
skills actually used.

### `tool_calls`

Each tool-call record contains:

| Key | Meaning and use |
| --- | --- |
| `tool` | Tool or capability name |
| `operation` | Operation invoked |
| `status` | `completed` or `failed` |
| `started_at` | Start time |
| `completed_at` | Completion time |
| `input_summary` | Audit-safe input summary |
| `output_summary` | Audit-safe output summary, or `null` |
| `error` | Error summary, or `null` |

Actual tool activity is recorded here. It is not predicted by the graph.

### `errors`

| Key | Meaning and use |
| --- | --- |
| `code` | Stable error code |
| `message` | Human-readable explanation |
| `at` | Error time |
| `retryable` | Whether another attempt may be appropriate |

### `approvals`

| Key | Meaning and use |
| --- | --- |
| `decision` | `approved` or `rejected` |
| `actor` | Human or authorized reviewer |
| `at` | Decision time |
| `note` | Explanation of the decision |

The arrays are empty when no error, skill, tool, or approval event occurred.

## Read resolution

### Current state read

1. Read the state key and selector from the graph node.
2. Use the node’s active `scope_context` to identify the appropriate
   `scope_id`.
3. Read `state_values[state_key].by_scope[scope_id].current`.
4. Copy the selected `scope_id` and value into the node-history input snapshot.

### Multi-value state read

For an `all` selector, the executor resolves all applicable scope identifiers
for the current invocation context and supplies their current values in
deterministic order. The runtime document records the exact resulting list.

Scope routing and hierarchy belong to the executor’s invocation context; the
runtime document stores the selected identifiers and values, not a separate
scope hierarchy.

### Node-history read

1. Select the source node’s history array.
2. Filter it using the graph selector and the current scope context.
3. Select `latest_successful`, `latest`, or `all`.
4. Copy each selected attempt, status, completion time, and result into
   `inputs.node_history`.

The receiving node therefore sees the prior node’s actual result directly.

## Atomic execution update

A successful node update follows this order:

1. Resolve and freeze state-value and node-history inputs.
2. Invoke the agent with the node prompt, result requirement, references,
   skills, and frozen inputs.
3. Validate the semantic result against the node category and routes.
4. Validate every state output against graph declarations.
5. Evaluate write policies without modifying current state.
6. Commit all state writes and append the completed node-history entry in one
   transaction.
7. Apply the selected Decide route and update disposition when applicable.
8. Update the runtime status.

If execution or validation fails, no state outputs commit. The runtime appends
a failed, blocked, skipped, or review-required history entry with an empty
`state_outputs` object.

## Cross-document validation

The standalone runtime JSON Schema validates object shape, required fields,
timestamps, status vocabulary, result shapes, and audit-record structures.

A graph-aware validator must additionally check:

1. Runtime graph ID, version, and hash match the executed graph.
2. Runtime metadata disposition belongs to `disposition_policy.levels`.
3. Every runtime state key exists in graph `state_keys`.
4. Each runtime state scope equals the graph state key’s scope.
5. Every stored state value satisfies the graph state key’s value schema.
6. Initial inputs are allowed only when the graph state key has `seeded: true`.
7. Write histories and current values satisfy the declared write policy.
8. Every node-history key exists in graph `nodes`.
9. Every node-history category matches the graph node category.
10. Attempts start at one, increase under the same scope context, and do not
    exceed `control.max_attempts`.
11. Input aliases and sources match graph `reads`.
12. Required reads resolve to at least one value or history entry.
13. Output aliases and state keys match graph `writes`.
14. Completed output values equal the corresponding committed state writes.
15. Node write sources resolve to the named node and attempt.
16. Completed Decide outcomes exist in the node’s `next` map.
17. Runtime disposition equals the graph-policy aggregation of all completed
    route contributions.
18. Skill calls resolve to skills bound to the node and match their digests.
19. Non-completed attempts do not modify `state_values`.
