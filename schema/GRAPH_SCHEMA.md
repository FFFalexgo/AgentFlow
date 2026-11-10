# Policy Workflow Graph Schema v2

## Purpose

The graph is the immutable authoring-time contract for an executable policy workflow. It states:

- which policy and knowledge artifacts govern execution;
- which nodes the agentic runtime may execute;
- what semantic result each node must communicate;
- how successful policy outcomes determine the next route; and
- how operational failures are handled.

The graph does not enumerate live case values, memory variables, or execution history. Each execution receives one memory file through the executor. Node history is stored separately by the executor.

## Execution model

```text
approved graph
     |
     | declares
     v
node prompt + result requirement + skills + routes
     |
     | runtime resolves
     v
agent input: memory + immutable references
     |
     | agent executes
     v
reads/writes memory
     |
     +--> returns semantic result --> recorded in node history
                                      |
                                      +--> Decide decision --> node.branches[decision].next
```

The runtime is assumed to be agentic. The graph does not select a human, service, or model as the executor. Execution model, skills used, tool calls, errors, approvals, and timing are recorded in node history.

## Root object

| Key | Type | Required | Design role |
| --- | --- | --- | --- |
| `graph_metadata` | object | yes | Identifies and versions the graph and records generation provenance |
| `policy_sources` | map | yes | Pins the immutable policy documents from which the graph is grounded |
| `segments` | array | no | Groups related nodes for source traceability and review without defining execution order |
| `entry_nodes` | string array | yes | Declares the node IDs at which execution may begin |
| `nodes` | map | yes | Contains the executable node contracts, keyed by stable node ID |

All maps use stable lowercase identifiers matching:

```text
^[a-z][a-z0-9_]*$
```

The root object is closed: keys outside this contract are rejected.

## `segments`

`segments` preserves the source decomposition produced by the SOPStruct
segmentation step. It identifies the exact SOPStruct segment from which each
adapted graph node originates. Each segment contains:

| Key | Meaning |
| --- | --- |
| `segment_id` | Stable machine-readable segment identity |
| `title` | Reader-facing segment title |
| `node_ids` | Nodes assigned to the segment |

For an adapted graph, the adapter assigns a target node to the segment
containing its mapped legacy SOPStruct node. A target node must not be assigned
to a different segment merely because its operation appears related. If one
target node maps legacy nodes from different segments, adaptation requires
review instead of choosing a segment silently.

Segments are source-provenance metadata. They do not create edges,
dependencies, entry points, or execution order. A segment may have an empty
`node_ids` array when its source content is descriptive and produces no
executable node.

When `segments` is present, segment IDs must be unique, every listed node ID
must exist, and each graph node must belong to exactly one segment.

## `graph_metadata`

`graph_metadata` identifies the exact graph artifact and the policy-generation act that produced it.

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

These fields audit graph construction. They do not control node execution.

## `policy_sources`

`policy_sources` is keyed by `source_id`. Each value contains:

| Key | Meaning and use |
| --- | --- |
| `title` | Reader-facing source name |
| `version` | Policy version or effective release |
| `uri` | Stable location from which the approved artifact can be resolved |

Every node has at least one `policy_refs` entry. A policy reference contains:

| Key | Meaning and use |
| --- | --- |
| `source_id` | Resolves to one key in `policy_sources` |
| `segment_id` | Identifies the SOPStruct source segment governing the node |
| `block_refs` | Optional ordered list of registered `block_id` values containing the exact policy text implemented by the node |

Policy references connect each node to its authoritative policy artifact and the SOPStruct segment from which the node was adapted. The agent interprets the policy content within that segment; deterministic code does not parse policy headings or manufacture finer-grained locators.

`block_refs` is added by the `node_block_reference` skill after graph
compilation. Each ID resolves against the authoritative `block-registry.json`;
the graph stores no block text, section locator, hash, or classification. The
list is nonempty, unique, and in registry source order when present. It is
optional for graphs authored before that skill, and required on every policy
reference in graphs produced by it.

## Node categories

Every node has one category. The category confines its semantic result and routing behavior.

| Category | Primary responsibility | Successful result behavior | Routing |
| --- | --- | --- | --- |
| `observe` | Acquire facts or evidence from documents, systems, or tools | Requires a summary and at least one evidence reference | Follow the node IDs in `next` |
| `process` | Calculate, transform, populate, consolidate, or prepare information | Requires a summary; evidence and reason codes are optional | Follow the node IDs in `next` |
| `decide` | Apply policy criteria and choose one bounded policy outcome | Requires a decision, summary, and evidence; decision must equal a key in `branches` | Follow the node IDs in the selected branch’s `next` |

The category describes the node’s primary behavior. Incidental calculation inside an Observe node does not change its category when its principal output is still an observation. A Decide node may calculate intermediate values while its defining behavior remains the selection of a policy outcome.

## Node contract

Each entry in `nodes` is keyed by its node ID. The node ID is not repeated inside the object.

| Key | Type | Required | Design role |
| --- | --- | --- | --- |
| `title` | string | yes | Short audit and user-interface label |
| `category` | enum | yes | Selects Observe, Process, or Decide result/routing behavior |
| `prompt` | string | yes | Complete executable instruction supplied to the node agent |
| `result_requirement` | string | yes | States what the semantic result must communicate |
| `policy_refs` | array | yes | Grounds the node in its source policy and SOPStruct segment |
| `knowledge_refs` | array | yes | Identifies non-policy knowledge available during execution |
| `skills` | array | yes | Identifies node-specific procedures or capabilities |
| `control` | object | yes | Governs missing inputs, invalid outputs, errors, and retries |
| `next` | string array | Observe and Process only | Lists the node IDs executed after successful completion |
| `branches` | map | Decide only | Defines allowed outcomes and the next-node list for each outcome |

### `prompt`

`prompt` tells the agent what operation to perform. The runtime combines it with the per-run memory, policy fragments, knowledge, skill instructions, and the result requirement.

### `result_requirement`

`result_requirement` is a required natural-language instruction describing the content expected in the node’s semantic result.

Example:

```json
"result_requirement": "Summarize which EI fields were found, identify ambiguity, and cite the supporting document regions."
```

It is not a memory schema, a declaration of variables to write, or a separate arbitrary response schema. Category rules provide the stable structural envelope; `result_requirement` supplies node-specific meaning.

Every completed semantic result is recorded in node history. For Observe and Process nodes, the requirement normally describes the summary, evidence, or explanation that must be retained. For Decide nodes, it also describes the policy-grounded explanation accompanying the bounded `decision`; that decision selects one key in `branches`.

### `knowledge_refs`

A knowledge reference contains:

| Key | Meaning and use |
| --- | --- |
| `ref` | Stable reference to approved knowledge or reference data |

Policy and knowledge serve different purposes:

- `policy_refs` explain which policy requirement governs the node.
- `knowledge_refs` provide immutable information the node may use to perform the requirement.

### `skills`

`skills` is an array of unique, safe directory names. Each name selects one validated `<policy-package>/skills/<name>/SKILL.md` directory for the node. Skills describe optional procedures available inside the node, and the agent decides whether to use them. Actual skill and tool operations are recorded in node history.

## Semantic node result

The agent returns a semantic `result` separately from edits made to the per-run memory.

Common result fields:

| Key | Meaning and use |
| --- | --- |
| `summary` | Free-form explanation of what the node observed, performed, or concluded |
| `decision` | Decide-only bounded value used to select one key in `branches` |
| `evidence_refs` | References supporting the result |
| `reason_codes` | Optional normalized explanation codes |

Result fields are bounded consistently with node history: `summary` is at most 10,000 characters, `decision` and each reason code are at most 128 characters, each evidence reference is at most 2,048 characters, and the evidence-reference and reason-code arrays contain at most 50 items. Outcomes and reason codes use the lowercase identifier format `^[a-z][a-z0-9_]*$`.

The result is stored in the executor-owned node-history file. Durable values or findings needed by later nodes belong in the per-run memory.

If the executor later exposes a read-only history tool, its availability and usage rules belong in the executor's shared guidance and configuration. They are not declared by the policy graph.

## `control`

`control` governs operational execution behavior. It holds exactly two members: `control_action`, which names one action per failure kind, and `max_attempts`:

```json
"control": {
  "control_action": {
      "on_broken_workspace": "fail",
      "on_missing_input": "retry",
      "on_invalid_output": "retry",
      "on_error": "needs_review"
  },
  "max_attempts": 2
}
```

Each key allows only the actions that are meaningful for its failure kind:

| Key | Allowed actions | Applies when |
| --- | --- | --- |
| `control_action.on_broken_workspace` | `needs_review`, `fail` | The node specification or a selected skill cannot be prepared |
| `control_action.on_missing_input` | `retry`, `block`, `needs_review`, `fail` | Required information cannot be obtained from memory, tools, or a human |
| `control_action.on_invalid_output` | `retry`, `needs_review`, `fail` | The semantic result or resulting memory is invalid |
| `control_action.on_error` | `retry`, `needs_review`, `fail` | The agent invocation failed, or resume found an unfinished checkpoint |
| `max_attempts` | Integer at least 1 | Maximum attempts for the same node activation, including the first attempt |

`retry` repeats the node while attempts remain and escalates to `needs_review` once they are exhausted. The other actions are terminal on the first failure. `on_broken_workspace` excludes `retry` because preparation reads only the graph and workspace, and excludes `block` because waiting cannot repair a broken package.

Operational failure does not select a business outcome route. A failed Decide attempt has no valid outcome; `control` determines whether the runtime retries, requests review, or fails.

## Routing

Successful control flow uses `next` only as a list of node IDs. An empty `next` array terminates that path.

Observe and Process nodes declare their successors directly:

```json
{
  "next": [
    "next_node"
  ]
}
```

Their successful execution always follows this list. They do not return a `decision`.

Decide nodes use `branches` instead of a top-level `next`. Each branch key is one allowed semantic outcome. Its `description` defines the meaning of that outcome, while its `next` array contains only successor node IDs:

```json
{
  "branches": {
    "within_cap": {
      "description": "The year-to-date EI deduction does not exceed the applicable annual cap.",
      "next": []
    },
    "over_cap": {
      "description": "The year-to-date EI deduction exceeds the applicable annual cap.",
      "next": [
        "prepare_review_note"
      ]
    }
  }
}
```

The agent returns one branch key as `result.decision`. The deterministic executor validates that key and obtains the successors as:

```text
Observe or Process -> node.next
Decide             -> node.branches[result.decision].next
```

The agent never returns or selects a node ID. Arrays support fan-out; an empty branch `next` array terminates that outcome.

## Node execution I/O

### Runtime input

The executor supplies:

- the node prompt and result requirement;
- the execution’s memory through Deep Agents memory;
- resolved policy fragments;
- resolved knowledge references;
- selected skill names; and
- the tools authorized for the node execution.

The graph does not declare a per-node subset of memory. Every node receives the same per-run memory. Human-defined fixed variables, when present, are defined inside that memory rather than in the graph.

### Agent response

```json
{
  "result": {
    "summary": "...",
    "evidence_refs": [],
    "reason_codes": []
  }
}
```

The agent updates memory through native Deep Agents memory and filesystem operations. Memory edits are not repeated in the structured response.

A Decide response additionally contains:

```json
{
  "result": {
    "decision": "<one key from node.branches>",
    "summary": "...",
    "evidence_refs": [
      "..."
    ]
  }
}
```

## Validation responsibilities

The JSON Schema validates document shape, required fields, primitive formats, category vocabulary, control configuration, and basic routing shape.

A deterministic graph-aware validator must also check:

1. Every entry node and route target exists.
2. Routes form a reachable directed acyclic graph.
3. Every policy reference resolves to a declared policy source.
4. Every knowledge and skill reference can be resolved.
5. Every Observe and Process `next` target exists.
6. Every Decide branch `next` target exists.
7. Observe and Process nodes declare `next` and do not declare `branches`.
8. Decide nodes declare at least one branch and do not declare a top-level `next`.
9. Every Decide outcome selected at runtime equals one key in that node’s `branches` map.

These checks connect keyed maps and graph topology, which a standalone generic JSON Schema cannot fully express.
