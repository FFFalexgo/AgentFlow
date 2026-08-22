# Executor data model and graph relationships

## Contract overview

The executor uses three versioned JSON documents plus two runtime models:

| Contract | Version | Defined by | Runtime representation |
| --- | --- | --- | --- |
| Policy graph | `2.0.0` | `schema/graph.schema.json` | `PolicyGraph` wrapping a `dict` |
| Human overlay | `2.1.0` schema ID | `schema/overlay.schema.json` | Optional document inside `PolicyGraph` |
| Node history | `1.3.0` | `schema/node-history.schema.json` | `HistorySession` wrapping a `dict` |
| Effective node execution input | Internal Python contract | `NodeExecutionSpec` dataclass | Immutable resolved node data |
| Semantic node result | Internal Pydantic contract aligned with history schema | `NodeResult` | Validated structured agent response |

JSON Schema provides structural validation. `executor.validation` adds reference, topology, category, execution-identity, and graph-aware history rules.

## Entity and relationship view

```mermaid
erDiagram
    POLICY_GRAPH ||--|| GRAPH_METADATA : has
    POLICY_GRAPH ||--|{ POLICY_SOURCE : declares
    POLICY_GRAPH ||--|{ ENTRY_NODE_REF : starts
    POLICY_GRAPH ||--|{ NODE : contains
    POLICY_GRAPH o|--|{ SEGMENT : groups
    NODE ||--|{ POLICY_REF : cites
    POLICY_REF }o--|| POLICY_SOURCE : source_id
    SEGMENT }o--|{ NODE : node_ids
    NODE ||--|| CONTROL_POLICY : governs
    NODE ||--o{ KNOWLEDGE_REF : declares
    NODE ||--o{ SKILL_BINDING : binds
    NODE ||--o{ ROUTE : routes_by_next_or_branch
    ROUTE }o--|| NODE : targets
    OVERLAY ||--|| TARGET_GRAPH : targets_exact_graph
    OVERLAY ||--o{ NODE_OVERLAY : augments
    NODE_OVERLAY }o--|| NODE : node_id
    NODE_OVERLAY ||--o{ KNOWLEDGE_REF : adds
    NODE_OVERLAY ||--o{ SKILL_BINDING : adds
    EXECUTION_HISTORY ||--|| HISTORY_METADATA : identifies
    EXECUTION_HISTORY ||--o{ HISTORY_ENTRY : appends
    HISTORY_ENTRY }o--|| NODE : node_id
    HISTORY_ENTRY ||--o| NODE_RESULT : contains_on_success
    HISTORY_ENTRY ||--o{ ERROR_RECORD : records
    HISTORY_ENTRY ||--o{ SKILL_CALL : reserves
    HISTORY_ENTRY ||--o{ TOOL_CALL : reserves
    HISTORY_ENTRY ||--o{ APPROVAL_RECORD : reserves
```

`POLICY_REF.segment_id` is structurally required, while segments themselves are optional. The current graph-aware validator verifies that each `source_id` exists, and when `segments` is present it verifies exactly one segment assignment for every node. It does not currently verify that each `POLICY_REF.segment_id` names a declared segment or matches the node's segment assignment.

## Policy graph

### Top-level shape

| Field | Type | Required | Meaning and constraints |
| --- | --- | --- | --- |
| `graph_metadata` | object | Yes | Stable graph and policy identity, schema version, lifecycle, generation provenance. |
| `policy_sources` | map of source ID to object | Yes | At least one named source; source IDs use lowercase identifier syntax. |
| `segments` | array | No | Optional named grouping of nodes; if present, every node must appear exactly once. |
| `entry_nodes` | unique array of node IDs | Yes | At least one independent path root, executed in declared order. |
| `nodes` | map of node ID to `NodeDefinition` | Yes | At least one executable node. |

All schema objects reject additional properties unless explicitly defined.

### Graph metadata

| Field | Type | Constraint |
| --- | --- | --- |
| `graph_id` | identifier | `^[a-z][a-z0-9_]*$` |
| `graph_version` | string | Non-empty |
| `schema_version` | string | Exactly `2.0.0` |
| `policy_id` | identifier | Used in workspace directory identity |
| `generated_at` | date-time string | JSON Schema format checked |
| `lifecycle_status` | enum | `generated`, `reviewed`, `approved`, or `retired` |
| `generator.model` | string | Non-empty provenance value |
| `generator.reasoning_effort` | string | Non-empty provenance value |

The executor validates but does not gate execution on a particular `lifecycle_status`.

### Policy sources, references, and segments

| Entity | Fields | Relationship |
| --- | --- | --- |
| `PolicySource` | `title`, `version`, `uri` | Declared under a source ID in `policy_sources`. |
| `PolicyRef` | `source_id`, `segment_id` | Every node requires at least one. The source must exist. |
| `SegmentDefinition` | `segment_id`, `title`, `node_ids` | Optional. Segment IDs must be unique and node assignments complete and non-overlapping when segments are supplied. |

The executor treats policy references as provenance. They are not added to the model prompt as additional policy instructions.

### Node definition

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `title` | non-empty string | Yes | Human-readable node name. |
| `category` | enum | Yes | `observe`, `process`, or `decide`. |
| `prompt` | non-empty string | Yes | Authoritative current-node instruction. |
| `result_requirement` | non-empty string | Yes | Output/evidence requirement appended to the prompt. |
| `policy_refs` | unique array | Yes, at least one | Source provenance. |
| `knowledge_refs` | unique array of `{ref}` | Yes, may be empty | External knowledge identifiers. |
| `skills` | unique array of safe names | Yes, may be empty | Skill directories selected from the policy package's `skills/` folder. |
| `control` | `ControlPolicy` | Yes | Missing-input, invalid-output, generic-error, and attempt behavior. |
| `next` | unique node ID array | For `observe` and `process` | Linear successor, empty for end of current path. |
| `branches` | outcome-keyed map | For `decide` | Outcome descriptions and their successor lists. |

`decide` requires `branches` and prohibits `next`. Other categories require `next` and prohibit `branches`.

### Node categories and results

| Category | Intended semantic role | Routing field | Result outcome | Evidence requirement |
| --- | --- | --- | --- | --- |
| `observe` | Extract or inspect facts. | `next` | Prohibited | At least one reference. |
| `process` | Transform, prepare, or update state. | `next` | Prohibited | Optional. |
| `decide` | Select one declared policy outcome. | `branches[outcome].next` | Required and must name a branch. | At least one reference. |

### Control policy

| Field | Allowed schema values | Runtime behavior |
| --- | --- | --- |
| `on_missing_input` | `block`, `needs_review`, `fail` | Applied to unresolved node/skill inputs or agent-reported `missing_input`. No retry is available in this field. |
| `on_invalid_output` | `retry`, `needs_review`, `fail` | Applied to missing/malformed structured response or category-invalid result. |
| `on_error` | `retry`, `needs_review`, `fail` | Applied to invocation errors and interrupted checkpoints. |
| `max_attempts` | Integer at least 1 | Bounds attempts for a node. An exhausted retry becomes `failed`. |

### Topology rules

```mermaid
flowchart LR
    E1["Entry A"] --> O["Observe"]
    O --> D{"Decide"}
    D -- outcome_one --> P["Process"]
    D -- outcome_two --> T1["Path end"]
    P --> T2["Path end"]
    E2["Entry B"] --> Q["Independent path"]
```

The runtime graph is more constrained than a general DAG:

- Every entry node must exist and must have no incoming route.
- Every route target must exist.
- Every node must be reachable from at least one entry node.
- Cycles are rejected.
- A non-decide node has at most one successor.
- Each decide branch has at most one successor.
- Incoming routes from distinct predecessor nodes are rejected.
- Multiple branches of the same decide node may target the same successor.
- Multiple independent entry paths are allowed and are executed sequentially in `entry_nodes` order.

This produces a set of deterministic, non-converging paths with branching decisions rather than an arbitrary fan-out/fan-in workflow graph.

## Overlay

An overlay is optional and graph-bound. It carries generated node output contracts and human-owned additive content; it cannot replace graph prompts, controls, categories, or routes.

### Shape

| Field | Type | Meaning |
| --- | --- | --- |
| `overlay_metadata.overlay_id` | identifier | Overlay identity. |
| `overlay_metadata.version` | non-empty string | Overlay version. |
| `overlay_metadata.target_graph.graph_id` | identifier | Must equal the loaded graph ID. |
| `overlay_metadata.target_graph.graph_hash` | `sha256:<64 lowercase hex>` | Must equal the canonical hash of `graph.json`. |
| `graph_guidance` | string, optional | Added to every node instruction when non-blank. |
| `hooks` | object, optional | Human-owned `pre_run` and `post_run` hook class references. |
| `nodes` | node-ID map | Per-node additive content; every named node must exist. |
| `nodes.<id>.guidance` | string, optional | Added only to that node's instruction when non-blank. |
| `nodes.<id>.knowledge_refs` | unique array, optional | Appended to graph references, deduplicated by `ref`. |
| `nodes.<id>.skills` | unique array, optional | Appended to graph skill names without duplicates. |
| `nodes.<id>.output_schema` | JSON Schema object, optional | Adds and validates fields inside `NodeResult.state_updates`; the runtime composes the complete result envelope from the graph node category. |

### Merge order

```mermaid
flowchart LR
    GK["Graph knowledge_refs"] --> MK["Merged knowledge refs"]
    OK["Overlay knowledge_refs"] --> MK
    GS["Graph skills"] --> MS["Merged skill names"]
    OS["Overlay skills"] --> MS
    MK --> ES["NodeExecutionSpec"]
    MS --> ES
```

Graph items appear first. Overlay knowledge references are appended only when their `ref` has not already appeared. Overlay skill names are appended only when the name has not already appeared. Returned knowledge-reference objects are copies, and skill names are immutable strings.

## Effective node execution specification

`NodeExecutionSpec` is an internal frozen dataclass that materializes the effective inputs for one attempt.

| Field | Source | Type | Consumer |
| --- | --- | --- | --- |
| `node_id` | Coordinator | string | Prompt, checkpoint thread ID, resource cache key. |
| `node` | Deep copy from graph | dictionary | Prompt assembly, category validation, route and control decisions. |
| `graph_guidance` | Overlay | string | Prompt assembly. |
| `node_guidance` | Overlay node | string | Prompt assembly. |
| `output_schema` | Overlay node | copied dictionary or `None` | Prompt assembly and post-parse result validation. |
| `knowledge_refs` | Graph plus overlay | tuple of dictionaries | Resolved contract data; not independently mounted or fetched by current `NodeExecutor`. |
| `skill_names` | Graph plus overlay | tuple of strings | Workspace-registry lookup and `/skills` backend construction. |

The constructor accepts an `ExecutionWorkspace` as an `InitVar`; the workspace itself is not retained as a dataclass field.

## Node result

The model returns a `NodeResult` through the Deep Agent structured response.

| Field | Type | Default | Bounds |
| --- | --- | --- | --- |
| `summary` | string | Required | Whitespace stripped; 1 to 10,000 characters. |
| `outcome` | identifier or null | `None` | 1 to 128 characters; lowercase identifier syntax. |
| `evidence_refs` | list of strings | Empty list | At most 50 unique values; each 1 to 2,048 stripped characters. |
| `reason_codes` | list of identifiers | Empty list | At most 50 unique values; each 1 to 128 characters. |
| `state_updates` | JSON object | Empty object | At most 100 dynamic keys proposed for executor-owned runtime state. |

Unknown envelope fields are forbidden. List uniqueness is enforced by a model-level validator. Category-specific requirements, including decision outcomes, are enforced by `validate_node_result()`. An optional overlay schema validates only `state_updates` through `validate_node_output_schema()`.

`missing_input` has special control meaning when present in `reason_codes`. Batch execution records a failure with no semantic result, even if the remaining fields would otherwise satisfy the category. Incremental conversation execution instead returns `waiting`, retains the current node, and does not finalize history or consume an attempt budget.

## Execution history

### Top-level shape

| Field | Type | Meaning |
| --- | --- | --- |
| `history_metadata` | object | Binds the file to one execution and one exact graph. |
| `hook_entries` | ordered array | Finalized lifecycle-hook attempts; empty when no hook has run. |
| `entries` | ordered array | Append-only finalized node attempts. |

### History metadata

| Field | Constraint | Runtime source |
| --- | --- | --- |
| `schema_version` | Current schema constant | Read from `node-history.schema.json` by `HistorySession.initialize()`. |
| `execution_id` | Non-empty string | Workspace execution ID. |
| `graph_id` | Graph identifier | Loaded graph. |
| `graph_version` | Non-empty string | Loaded graph. |
| `graph_hash` | Canonical SHA-256 string | Loaded graph. |
| `created_at` | Timezone-aware date-time | Supplied timestamp or current UTC. |

### History entry

| Field | Type | Runtime behavior |
| --- | --- | --- |
| `node_id` | identifier | Must name the coordinator's current graph node during replay. |
| `attempt` | integer at least 1 | Contiguous per node and no greater than `max_attempts`. |
| `category` | node category enum | Must equal the graph node category. |
| `status` | `completed`, `failed`, `blocked`, or `needs_review` | Final state of this attempt. |
| `started_at`, `completed_at` | date-time strings | Captured around the attempt; interrupted synthetic entries use the same current timestamp for both. |
| `result` | `NodeResult` or null | Present for completed attempts; runtime writes null on failures. |
| `next_nodes` | unique node ID array | Graph-derived on success; empty on non-completed entries. |
| `agent_record` | object or null | Configured provider, model, and reasoning effort; null if failure occurred before agent invocation. |
| `usage` | object or null | Model-call count, per-tool call counts, aggregate token counts, and provider-reported model latency. Null when no model usage was returned. |
| `errors` | array | Empty on success; runtime writes one record for each failed/terminal attempt. |

### Nested audit records

Lifecycle-hook entries reuse node ID, attempt, timing, status, agent, usage, and error concepts. Their `result` is a `HookResult` containing a summary and optional dynamic state updates. They use `hook_class` for the audited `<path>:<class>` reference and omit graph category and routing fields.

Every hook-history entry contains `node_id`, `hook_class`, `attempt`, `status`, `started_at`, `completed_at`, `result`, `agent_record`, `usage`, and `errors`. Deterministic hooks store null `agent_record` and `usage` values. Agent-backed hooks record identity and aggregate usage. Completed hooks require a result and no errors; failed hooks require a null result and at least one error.

| Record | Required content | Current producer behavior |
| --- | --- | --- |
| `AgentRecord` | `provider`, `model`, `reasoning_effort` | Populated from executor configuration whenever an invoked agent attempt is recorded. |
| `Usage` | Model-call count, per-tool call counts, four token counts, and model latency | Tool names come directly from generic tool-start callbacks; arguments and outputs are not retained. |
| `ErrorRecord` | Identifier code, message, timestamp, retryable flag | One record written for all runtime failure paths. |

### History consistency layers

```mermaid
flowchart TD
    J["node-history.json"] --> S["JSON Schema validation"]
    S --> I["Execution and graph identity checks"]
    I --> G["Graph-aware attempt, category, and successful-route checks"]
    G --> R["Coordinator schedule replay"]
    R --> C["Safe continuation or reconstructed terminal status"]
```

| Layer | Examples of enforced rules |
| --- | --- |
| JSON Schema | Required fields, types, status/result relationships, category result shape, bounded values. |
| `validate_history()` | Execution ID, graph ID, graph version, and graph hash match expected values. |
| `validate_history_graph()` | Node exists, category matches, attempts are contiguous and bounded, successful outcome/route matches graph. |
| `ExecutionCoordinator._rebuild_from_history()` | Entries follow the exact deterministic schedule, retry controls agree with history, and nothing follows a terminal attempt. |

### Atomic append

`HistorySession.append()` deep-copies the proposed entry into memory, validates the complete document, writes a temporary JSON file in the history directory, flushes and `fsync`s it, and replaces the destination with `os.replace()`. If validation or writing fails, the in-memory append is rolled back. The caller's entry object is never retained.

Node wall-clock latency remains derivable from `started_at` and `completed_at`. `usage.model_latency_ms` sums provider-reported inference latency where available. Optional `model-calls.jsonl` records the same minimal token categories and latency per successful call without duplicating identity or status fields.

## Workspace data relationships

```mermaid
flowchart TD
    PP["Original policy package"] -->|load and validate| PG["PolicyGraph"]
    PP -->|byte snapshots| AU["workspace/audit"]
    GR["Graph resources"] -->|copy, reject symlinks| RS["workspace/resources"]
    RR["RunRequest"] -->|metadata and selected retention| RQ["workspace/request"]
    GP["Bundled executor guidance"] --> EP["workspace/.agents/executor.md"]
    PG --> HM["History metadata"]
    PG --> CO["Coordinator routing"]
    RS --> AG["Current node agent"]
    RQ -->|bounded document tools| AG
    ST["workspace/runtime-state.json"] -->|inject current JSON| AG
    NH["workspace/node-history.json"] --> AG
    AG -->|NodeResult + state_updates| CO
    CO -->|merge validated updates| ST
    CO -->|atomic append| NH
    CP["Raw SQLite checkpoints"] -->|interruption evidence only| CO
```

The `.complete` marker indicates successful workspace construction, not successful graph execution. Execution completion is reconstructed from graph position and finalized history.

## Skill registry data

| Concept | Format or rule |
| --- | --- |
| Skill name | Safe direct-child directory name |
| Canonical source | `<policy-package>/skills/<name>/SKILL.md` |
| Initialization | Workspace validates and indexes every skill once |
| Runtime lookup | `ExecutionWorkspace.skills[name]` |
| Agent virtual path | `/skills/<name>` |
| Visibility | Only names selected by the current node are listed and routed |

The registry is in-memory workspace state. The canonical policy package remains the source of skill files when a workspace is loaded.

## Canonical graph identity

The graph hash is:

```text
sha256(UTF-8 JSON with sorted keys and separators ',' and ':')
```

The returned value is prefixed with `sha256:`. Whitespace and object key order do not affect it; array order does. This hash binds overlays and history to exact graph content.
