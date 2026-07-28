# Policy Workflow Graph Schema

## Purpose

The graph is the immutable authoring-time contract for an executable policy
workflow. It states:

- which policy and knowledge artifacts govern execution;
- which scoped state values may exist;
- which nodes the agentic runtime may execute;
- which inputs each node receives;
- which state values each node may write;
- what semantic result each node must communicate;
- how successful policy outcomes determine the next route; and
- how operational failures are handled.

The graph does not contain live case values or execution history. Those are
stored in the runtime-state document defined by `runtime-state.schema.json`.

## Execution model

```text
approved graph
     |
     | declares
     v
node prompt + result requirement + reads + writes + skills + routes
     |
     | runtime resolves
     v
agent input: state_values + node_history + immutable references
     |
     | agent returns
     v
state_outputs + semantic result
     |
     +--> validated state_outputs --> runtime.state_values
     |
     +--> complete execution record --> runtime.node_history
     |
     +--> Decide outcome --> node.next route
```

The runtime is assumed to be agentic. The graph does not select a human,
service, or model as the executor. Execution model, prompt hash, skills used,
tool calls, errors, approvals, and timing are recorded as runtime history.

## Root object

| Key | Type | Required | Design role |
| --- | --- | --- | --- |
| `graph_metadata` | object | yes | Identifies and versions the graph and records generation provenance |
| `policy_sources` | map | yes | Pins the immutable policy documents from which the graph is grounded |
| `scopes` | map | yes | Declares the policy-specific storage grains used by state values |
| `disposition_policy` | object | yes | Defines the policy-specific final severity vocabulary and aggregation rule |
| `state_keys` | map | yes | Defines every typed value that may enter or persist in case working state |
| `entry_nodes` | string array | yes | Declares the node IDs at which execution may begin |
| `nodes` | map | yes | Contains the executable node contracts, keyed by stable node ID |

All maps use stable lowercase identifiers matching:

```text
^[a-z][a-z0-9_]*$
```

The root object is closed: keys outside this contract are rejected.

## `graph_metadata`

`graph_metadata` identifies the exact graph artifact and the policy-generation
act that produced it.

| Key | Meaning and use |
| --- | --- |
| `graph_id` | Stable identity shared by all versions of the same workflow |
| `graph_version` | Version of the graph content; the runtime pins this value |
| `schema_version` | Version of the structural graph schema |
| `policy_id` | Stable business identifier of the policy represented by the graph |
| `generated_at` | Timestamp at which this graph artifact was generated |
| `lifecycle_status` | `generated`, `reviewed`, `approved`, or `retired`; production execution should require `approved` |
| `generator` | Reproducibility information for the graph-generation operation |

`generator` contains:

| Key | Meaning and use |
| --- | --- |
| `model` | Model or generation system that produced the graph |
| `reasoning_effort` | Generation setting retained for reproducibility |
| `prompt_hash` | SHA-256 hash of the generation prompt |
| `source_bundle_hash` | SHA-256 hash of the complete source-policy bundle |

These fields audit graph construction. They do not control node execution.

## `policy_sources`

`policy_sources` is keyed by `source_id`. Each value contains:

| Key | Meaning and use |
| --- | --- |
| `title` | Reader-facing source name |
| `version` | Policy version or effective release |
| `uri` | Stable location from which the approved artifact can be resolved |
| `content_hash` | SHA-256 digest that pins the exact source bytes |

Every node has at least one `policy_refs` entry. A policy reference contains:

| Key | Meaning and use |
| --- | --- |
| `source_id` | Resolves to one key in `policy_sources` |
| `locator` | Identifies the exact section, paragraph, table, or fragment governing the node |
| `content_hash` | Confirms that the referenced fragment belongs to the pinned source version |

Policy references answer why a node exists and provide a direct audit trail from
executable behavior back to source text.

## `scopes`

A scope is a logical storage grain, such as `run`, `subject`, or `document`.
Each scope definition contains:

| Key | Meaning and use |
| --- | --- |
| `description` | Business meaning of the scope |
| `parent` | Optional enclosing scope used to form a hierarchy |

Example hierarchy:

```text
subject
└── document

run
```

A state key declares exactly one scope. Multiplicity is represented by runtime
scope instances, not by assigning several scope names to a state key.

For example, a document-scoped `ytd_ei` key may have one runtime value for
`document_17` and another for `document_18`. Both values still have the single
declared scope `document`.

At runtime, each state key stores its concrete values under
`state_values.<state_key>.by_scope`. For example, `document_17` and
`document_18` can hold separate values for the same document-scoped state key.
The node record’s `scope_context` identifies which scoped values were active
for that execution.

## `disposition_policy`

`disposition_policy` defines how node-level policy findings contribute to the
overall case disposition.

| Key | Meaning and use |
| --- | --- |
| `levels` | Ordered or policy-defined vocabulary such as `clear`, `suspicious`, and `reject` |
| `default` | Disposition used when no route contributes a different value |
| `aggregation` | `max_severity`, `first_non_default`, or `custom` |
| `custom_rule_ref` | Required only for `custom`; resolves the approved aggregation procedure |

A Decide route may contribute one `disposition`. The runtime combines all
contributions according to this policy and stores the current result in
`runtime_metadata.disposition`.

## `state_keys`

`state_keys` is the typed data contract for case working state. Each entry is
keyed by the stable state-key name and contains:

| Key | Meaning and use |
| --- | --- |
| `description` | Semantic definition of the value |
| `scope` | Singular logical storage grain |
| `seeded` | Whether the value may be supplied before graph execution |
| `write_policy` | Mutation and collection behavior enforced by the state store |
| `storage` | Whether the runtime stores the value inline or stores a handle |
| `value_schema` | JSON Schema used to validate one logical value or one appended item |

### Seeded state

`seeded: true` permits an input system to initialize the state key before any
node runs. Examples include a document handle, execution date, or case profile.

`seeded: false` requires at least one graph node to declare the state key in
`writes`.

### Write policies

| Mode | Runtime behavior |
| --- | --- |
| `once_per_scope` | One committed value may exist for each scope instance |
| `versioned` | Each accepted replacement appends an immutable write record; the latest record is current |
| `append` | Each accepted output adds one item to an ordered store-managed collection |
| `append_unique` | Adds one collection item only when its configured identity does not already exist |

`append_unique` requires `identity_paths`, expressed as JSON Pointer paths into
one appended item.

The write policy determines logical multiplicity. An ordinary JSON array may
still be one `versioned` logical value when its `value_schema` declares an
array. Conversely, an `append` state key uses `value_schema` for one appended
item and the state store constructs the collection.

### Storage

- `inline` stores the validated value directly in runtime state.
- `handle` stores a compact reference to a larger artifact. The referenced
  bytes are not injected into every agent prompt.

## Node categories

Every node has one category. The category confines its semantic result and
routing behavior.

| Category | Primary responsibility | Successful result behavior | Routing |
| --- | --- | --- | --- |
| `observe` | Acquire facts or evidence from documents, systems, or tools | Requires a summary and at least one evidence reference | `on_complete` or terminal |
| `process` | Calculate, transform, populate, consolidate, or prepare information | Requires a summary; evidence and reason codes are optional | `on_complete` or terminal |
| `decide` | Apply policy criteria and choose one bounded policy outcome | Requires an outcome, summary, and evidence; outcome must equal a key in `next` | One route per declared outcome |

The category describes the node’s primary behavior. Incidental calculation
inside an Observe node does not change its category when its principal output
is still an observation. A Decide node may calculate intermediate values while
its defining behavior remains the selection of a policy outcome.

## Node contract

Each entry in `nodes` is keyed by its node ID. The node ID is not repeated
inside the object.

| Key | Type | Required | Design role |
| --- | --- | --- | --- |
| `title` | string | yes | Short audit and user-interface label |
| `category` | enum | yes | Selects Observe, Process, or Decide result/routing behavior |
| `prompt` | string | yes | Complete executable instruction supplied to the node agent |
| `result_requirement` | string | yes | States what the semantic result must communicate |
| `policy_refs` | array | yes | Grounds the node in exact policy locations |
| `knowledge_refs` | array | yes | Pins immutable non-policy knowledge available during execution |
| `skills` | array | yes | Pins node-specific procedures or capabilities |
| `reads` | object | yes | Declares state and history inputs resolved before execution |
| `writes` | map | yes | Declares state outputs the node is permitted to commit |
| `control` | object | yes | Governs missing inputs, invalid outputs, errors, and retries |
| `next` | map | yes | Owns all successful policy routing from this node |

### `prompt`

`prompt` tells the agent what operation to perform. The runtime combines it
with resolved reads, policy fragments, knowledge, skill instructions, and the
result requirement.

### `result_requirement`

`result_requirement` is a required natural-language instruction describing the
content expected in the node’s semantic result.

Example:

```json
"result_requirement": "Summarize which EI fields were found, identify ambiguity, and cite the supporting document regions."
```

It is not a separate arbitrary response schema. Category rules provide the
stable structural envelope; `result_requirement` supplies node-specific
meaning.

### `knowledge_refs`

A knowledge reference contains:

| Key | Meaning and use |
| --- | --- |
| `ref` | Stable reference to approved knowledge or reference data |
| `digest` | SHA-256 digest pinning the exact version |
| `locator` | Optional subsection or record to expose to the node |

Policy and knowledge serve different purposes:

- `policy_refs` explain which policy requirement governs the node.
- `knowledge_refs` provide immutable information the node may use to perform
  the requirement.

### `skills`

Each skill binding contains:

| Key | Meaning and use |
| --- | --- |
| `ref` | Versioned skill reference |
| `digest` | Digest of the exact skill content |
| `use` | `required` when the node must apply the skill, or `available` when the agent may choose it |

Skills describe procedures available inside the node. They do not predict
external effects. Actual skill and tool operations are recorded in runtime
node history.

## `reads`

`reads` has two explicit namespaces that match the runtime document:

```json
{
  "reads": {
    "state_values": {},
    "node_history": {}
  }
}
```

Each map key is an agent-facing alias. The runtime resolves the binding before
execution and exposes the selected value or history entry under that alias.

### `reads.state_values`

A state-value read contains:

| Key | Meaning and use |
| --- | --- |
| `state_key` | Resolves to one contract in graph `state_keys` |
| `selector` | Chooses the runtime scope instances whose current values are read |
| `required` | Determines whether absence invokes `control.on_missing_input` |

State selector modes:

| Mode | Behavior |
| --- | --- |
| `current` | Reads the value at the state key’s declared scope instance in the current node context |
| `all` | Reads all current values under the current instance of `within`; returns an array |

`all` requires `within`, which must name a declared scope. The runtime uses the
scope hierarchy to find matching descendant instances.

### `reads.node_history`

A node-history read contains:

| Key | Meaning and use |
| --- | --- |
| `node_id` | Identifies the source node whose append-only history is read |
| `selector` | Chooses entries from that node’s history |
| `required` | Determines whether absence invokes `control.on_missing_input` |

History selector fields:

| Key | Behavior |
| --- | --- |
| `mode: latest_successful` | Returns the newest matching entry with `status: completed` |
| `mode: latest` | Returns the newest matching entry regardless of status |
| `mode: all` | Returns all matching entries in append order |
| `within` | Names the declared scope whose current runtime instance filters matching history entries |

A selected history input is the complete history entry, including its status,
semantic result, committed state outputs, and audit information.

A node-history read creates a data dependency even though it does not reference
a state key. The semantic validator must confirm that the source node executes
upstream and that required history is available on every path reaching the
consumer.

## `writes`

`writes` maps an agent-facing output alias to one declared state key:

```json
{
  "writes": {
    "ytd_ei": {
      "state_key": "ytd_ei"
    }
  }
}
```

`writes` may be empty. A node can produce only a semantic result, such as a
Decide outcome retained in node history.

For a successful node with declared writes:

1. `state_outputs` must contain every declared alias and no undeclared alias.
2. Each value is validated against its state key’s `value_schema`.
3. Scope and write-policy rules are checked.
4. The complete output bundle commits atomically.
5. The runtime copies the committed bundle into the node-history entry for
   auditing.

If unavailable information is an acceptable business result, the state key’s
`value_schema` must explicitly allow `null`. Missing an output alias is not a
partial successful commit.

## Semantic node result

The agent returns a semantic `result` separately from `state_outputs`.

Common result fields:

| Key | Meaning and use |
| --- | --- |
| `summary` | Free-form explanation of what the node observed, performed, or concluded |
| `outcome` | Decide-only bounded value used to select one key in `next` |
| `evidence_refs` | References supporting the result |
| `reason_codes` | Optional normalized explanation codes |

The result is stored in `runtime.node_history[node_id]`. Downstream nodes may
consume it through `reads.node_history`.

Structured domain values needed independently of the producing node belong in
`state_values`. Explanations and conclusions tied to the node execution belong
in node history.

## `control`

`control` governs operational execution behavior:

| Key | Allowed behavior |
| --- | --- |
| `on_missing_input` | `block`, `skip`, `needs_review`, or `fail` |
| `on_invalid_output` | `retry`, `needs_review`, or `fail` |
| `on_error` | `retry`, `needs_review`, or `fail` |
| `max_attempts` | Maximum attempts for the same node and scope context, including the first attempt |

Operational failure does not select a business outcome route. A failed Decide
attempt has no valid outcome; `control` determines whether the runtime retries,
requests review, or fails.

## `next`

`next` is the sole source of successful control flow.

Observe and Process nodes may use:

```json
{
  "next": {
    "on_complete": {
      "to": [
        "next_node"
      ]
    }
  }
}
```

They may use an empty object when terminal.

Decide nodes declare one route per allowed result outcome:

```json
{
  "next": {
    "within_cap": {
      "to": [],
      "disposition": "clear"
    },
    "over_cap": {
      "to": [
        "prepare_review_note"
      ],
      "disposition": "suspicious"
    }
  }
}
```

`to` is an array to support fan-out. `to: []` terminates that outcome. A route’s
optional disposition contributes to the runtime’s aggregated case disposition.

## Node execution I/O

### Runtime input

The executor supplies:

```json
{
  "state_values": {
    "<state alias>": "<resolved current value or array>"
  },
  "node_history": {
    "<history alias>": "<selected entry or ordered entry array>"
  }
}
```

The executor also supplies the node prompt, result requirement, resolved policy
fragments, knowledge references, and skill bindings.

### Agent response

```json
{
  "state_outputs": {
    "<write alias>": "<candidate value>"
  },
  "result": {
    "summary": "...",
    "evidence_refs": [],
    "reason_codes": []
  }
}
```

A Decide response additionally contains:

```json
{
  "result": {
    "outcome": "<one key from node.next>",
    "summary": "...",
    "evidence_refs": [
      "..."
    ]
  }
}
```

## Validation responsibilities

The JSON Schema validates document shape, required fields, primitive formats,
category vocabulary, write-policy configuration, and basic routing shape.

A deterministic graph-aware validator must also check:

1. Every entry node and route target exists.
2. Routes form a reachable directed acyclic graph.
3. Every policy reference resolves to a pinned policy source.
4. Every knowledge and skill reference resolves to its pinned digest.
5. Every scope parent and selector scope exists and the scope hierarchy is
   acyclic.
6. Every state read and write references a declared state key.
7. Every node-history read references an existing upstream node.
8. A node does not read its own history.
9. Required state and history inputs are available on every executable path.
10. Every non-seeded state key has at least one writer.
11. A node does not bind multiple write aliases to the same state key.
12. Every route disposition exists in `disposition_policy.levels`.
13. The default disposition exists in the declared level vocabulary.
14. Observe and Process nodes use only `on_complete` or terminal routing.
15. Every Decide outcome selected at runtime equals one key in that node’s
    `next` map.

These checks connect keyed maps and graph topology, which a standalone generic
JSON Schema cannot fully express.
