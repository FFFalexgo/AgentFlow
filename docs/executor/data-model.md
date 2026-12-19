# Executor data model and graph relationships

## Contract overview

The executor uses three versioned JSON documents plus two runtime models:

| Contract | Version | Defined by | Runtime representation |
| --- | --- | --- | --- |
| Policy graph | `2.0.0` | `schema/graph.schema.json` | `PolicyGraph` wrapping a `dict` |
| Human overlay | `2.2.0` schema ID | `schema/overlay.schema.json` | Optional document inside `PolicyGraph` |
| Node history | `1.4.0` | `schema/node-history.schema.json` | `HistorySession` wrapping a `dict` |
| Effective node execution input | Internal Python contract | `NodeExecutionSpec` dataclass | Immutable resolved node data |
| Semantic node result | Internal Pydantic contract aligned with history schema | `NodeResult` | Validated structured agent response |

JSON Schema provides structural validation. `executor.validation` adds reference, topology, category, execution-identity, and graph-aware history rules.

Node/hook `agent_record` holds the handle's `ModelMetadata` (`model_id`, provider, parameters, and alias/region when known) once per attempt; see [the history contract](../../schema/NODE_HISTORY_SCHEMA.md#agent-record).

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
| `entry_nodes` | unique array of node IDs | Yes | At least one independent path root, executed sequentially in declared order. |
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

| Category | Intended semantic role | Routing field | Result decision | Evidence requirement |
| --- | --- | --- | --- | --- |
| `observe` | Extract or inspect facts. | `next` | Prohibited | At least one reference. |
| `process` | Transform, prepare, or update state. | `next` | Prohibited | Optional. |
| `decide` | Select one declared policy outcome. | `branches[decision].next` | Required and must name a branch; `not_applicable` only when `reason_codes` contains `missing_input`. | At least one reference. |

### Control policy

`control` holds exactly two members: `control_action`, naming one action per failure kind, and `max_attempts`.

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

Each failure kind allows only the actions that are meaningful for it, because an authoring agent chooses these values rather than a script.

| Field | Allowed actions | Applies to |
| --- | --- | --- |
| `on_broken_workspace` | `needs_review`, `fail` | The node specification or selected skill cannot be prepared. Retry is excluded because preparation reads only the graph and workspace, so it fails identically every attempt; block is excluded because waiting cannot repair a broken package. |
| `on_missing_input` | `retry`, `block`, `needs_review`, `fail` | The agent reported `missing_input` in `reason_codes`. Block is available because the execution can wait for the information. |
| `on_invalid_output` | `retry`, `needs_review`, `fail` | Missing, malformed, or category-invalid structured response. |
| `on_error` | `retry`, `needs_review`, `fail` | Invocation raised, or resume found an unfinished checkpoint. |
| `max_attempts` | Integer at least 1 | Bounds attempts for the node, shared by every failure kind. |

`retry` repeats the node while attempts remain, then escalates to `needs_review`. The other actions are terminal on the first failure, producing `blocked`, `needs_review`, and `failed` respectively.

`provider.ProviderError` and its subclasses are an exception to configurable controls: they are classified as `provider_failure` and always produce terminal `failed` with `retryable=false`, including after resume, regardless of `on_error` and remaining attempts. Other invocation exceptions are classified as `invocation_error`; an `error_code` attribute alone does not affect classification.

### Topology rules

```mermaid
flowchart LR
    E["Entry"] --> O["Observe"]
    O --> D{"Decide"}
    D -- outcome_one --> P["Process"]
    D -- outcome_two --> Q["Alternate process"]
    P --> M["Merge"]
    Q --> M
    E2["Independent entry"] --> R["Independent path"]
```

The runtime graph is more constrained than a general DAG:

- Every entry node must exist and must have no incoming route.
- Every route target must exist.
- Every node must be reachable from at least one entry node.
- Cycles are rejected.
- A non-decide node has at most one successor.
- Each decide branch has at most one successor.
- Incoming routes from distinct predecessor nodes are allowed as an OR-merge when all predecessors belong to one entry path; the merge runs when the selected branch reaches it.
- Multiple branches of the same decide node may target the same successor.
- Multiple independent entry paths are allowed and execute sequentially in `entry_nodes` order.
- Entry paths may not converge because the shared downstream nodes would execute once per entry.

This produces deterministic independent paths with branching decisions and intra-path OR-merges. Fan-out, cross-entry convergence, and parallel execution remain unsupported.

## Overlay

An overlay is optional, human-owned, and additive. It cannot replace graph prompts, controls, categories, or routes.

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
| `nodes.<id>.hooks` | object, optional | Human-owned `pre_node` and `post_node` hook class references for that node. |
| `nodes.<id>.knowledge_refs` | unique array, optional | Appended to graph references, deduplicated by `ref`. |
| `nodes.<id>.skills` | unique array, optional | Appended to graph skill names without duplicates. |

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
| `knowledge_refs` | Graph plus overlay | tuple of dictionaries | Resolved contract data; not independently mounted or fetched by current `NodeExecutor`. |
| `skill_names` | Graph plus overlay | tuple of strings | Workspace-registry lookup and `/skills` backend construction. |
| `local_tool_references` | Overlay node `local_tools` | tuple of strings | Loaded into `BaseTool` objects by `load_node_tools()` and passed to this node's agent. |
| `mcp_tool_references` | Overlay node `mcp_tools` | tuple of strings | Loaded from MCP servers into `BaseTool` objects by `load_node_tools()` and passed to this node's agent. |
| `local_tool_configs` / `mcp_tool_configs` | Overlay node `local_tools` / `mcp_tools` | dict of tool reference to `ToolConfig` | `max_call_cnt` is enforced per node attempt by `ToolControlMiddleware`; `None` means unlimited. |

The constructor accepts an `ExecutionWorkspace` as an `InitVar`; the workspace itself is not retained as a dataclass field.

## Node result

The model returns a `NodeResult` through the Deep Agent structured response.

| Field | Type | Default | Bounds |
| --- | --- | --- | --- |
| `summary` | string | Required | Whitespace stripped; 1 to 10,000 characters. |
| `decision` | identifier or null | `None` | 1 to 128 characters; lowercase identifier syntax. |
| `evidence_refs` | list of strings | Empty list | At most 50 unique values; each 1 to 2,048 stripped characters. |
| `reason_codes` | list of identifiers | Empty list | At most 50 unique values; each 1 to 128 characters. |

Unknown fields are forbidden. List uniqueness is enforced by a model-level validator. Category-specific requirements are enforced separately by `validate_node_result()`.

`missing_input` has special control meaning when present in `reason_codes`: the coordinator records a failure with no semantic result, even if the remaining fields would otherwise satisfy the category.

## Execution history

### Top-level shape

| Field | Type | Meaning |
| --- | --- | --- |
| `history_metadata` | object | Binds the file to one execution and one exact graph. |
| `hook_entries` | ordered array | Finalized hook attempts for every phase; empty when no hook has run. |
| `entries` | ordered array | Append-only finalized node attempts. |

### History metadata

| Field | Constraint | Runtime source |
| --- | --- | --- |
| `schema_version` | `1.4.0`, current format only | Constant in the history schema used by `HistorySession.initialize()`. |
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
| `agent_record` | object or null | Model attribution (`ModelMetadata`: `model_id`, `provider`, `parameters`, and `alias`/`region` when known); null when no model was resolved. |
| `errors` | array | Only present on non-completed entries; contains one error record describing the failure. Always recorded regardless of tracking settings. |
| `usage` | object or null | Aggregate input, output, cache-read, and cache-write tokens plus Bedrock model latency for model calls completed during the attempt. Omitted entirely when usage tracking is disabled. |
| `trajectory` | object or null | Full LLM conversation trace with per-turn messages, tool calls, and token usage. Omitted entirely when trajectory tracking is disabled. |

### Usage and trajectory detail

Both fields can be disabled independently in `config/agents.toml`:

```toml
[tracking]
usage = false       # omits "usage" from history entries and execution_graph_summary
trajectory = false  # omits "trajectory"; the audit/trajectories/ backup is still written
```

When disabled, the field is omitted entirely rather than set to `null`. `errors` tracking is independent of both settings and always recorded.

Usage is recorded at two granularities that share the same invariant:

| Level | Location | Source |
| --- | --- | --- |
| Entry-level aggregate | `entry.usage` | `ModelUsageRecorder.snapshot()`, summed across all model calls in the attempt |
| Per-turn | `entry.trajectory.turns[].usage` | The provider's `response_metadata["model_usage"]` record |

Both surfaces read the provider's `model_usage` record without conversion. For turns captured in the trajectory, the shared fields (`input_tokens`, `output_tokens`, `cache_read_tokens`, `cache_write_tokens`, `model_latency_ms`) agree with the aggregate, except that an attempt can also include terminal-error usage that has no turn. `entry.usage.call_latency_ms` has no per-turn counterpart: the recorder measures it around each model call, including failed calls. Saved aggregates omit `total_tokens` and `cost`; turn records include `total_tokens`.

`build_execution_summary()` computes `execution_graph_summary` once at finalize time from all node and hook entries, e.g.:

```json
{
  "total_nodes": 5,
  "total_hooks": 1,
  "total_turns": 11,
  "total_tool_invocations": 11,
  "tools_used": ["HookResult", "NodeResult", "list_request_documents", "read_file", "read_request_document"],
  "total_usage": {"input_tokens": 82330, "output_tokens": 5036, "cache_read_tokens": 38044, "cache_write_tokens": 44154, "model_latency_ms": 65686, "call_latency_ms": 67930},
  "total_elapsed_ms": 68175,
  "nodes_by_status": {"completed": 5, "failed": 0, "blocked": 0, "needs_review": 0}
}
```

The `trajectory` field groups an attempt's flat message list into turns:

| Field | Description |
| --- | --- |
| `turn_index` | 0-based position within the attempt |
| `request_message` | Non-AI message that triggered the call |
| `response_message` | Model's response content (no `tool_calls`) |
| `tool_invocations` | Tools called and results, paired by `tool_call_id` |
| `usage` | Per-turn token counts and model latency |

A raw, unstructured copy of the same messages is always written to `audit/trajectories/<node_or_hook_id>-<attempt>.json`, independent of the `tracking.trajectory` setting.

### Nested audit records

Lifecycle-hook entries reuse attempt, timing, status, agent, usage, and error concepts. Their `result` is a `HookResult` containing an optional complete memory replacement, with a `structured_result` that stays null unless a `no_llm` node's `pre_node` hook supplies one; a `pre_node` hook on a `no_llm` decide node instead returns a `HookResultWithDecision`, which also carries the selected `decision`. They use `hook_class` for the audited `<path>:<class>` reference and omit graph category and routing fields.

Every hook-history entry contains `phase`, `node_id`, `node_attempt`, `hook_class`, `attempt`, `status`, `started_at`, `completed_at`, `result`, `agent_record`, `usage`, and `errors`. `phase` is `pre_run`, `post_run`, `pre_node`, or `post_node`. `node_id` names the target graph node for node hooks and is null for graph hooks; `node_attempt` binds a `post_node` entry to the node attempt it reviewed and is null otherwise. Deterministic hooks store null `agent_record` and `usage` values. Agent-backed hooks record the configured hook model and any collected usage. Completed hooks require a result and no errors; failed hooks require a null result and at least one error.

| Record | Required content | Current producer behavior |
| --- | --- | --- |
| `ModelMetadata` | `model_id`, `provider`, `parameters` | Populated whenever an invoked agent attempt is recorded. |
| `Usage` | Four token counts, provider-reported model latency, and client call latency in milliseconds | `ModelUsageRecorder` sums provider `model_usage` records into a `UsageTotals` across all model calls in one node attempt. Session totals are derived rather than persisted. |
| `SkillCall` | Skill name, status, timestamps, summary | Defined by schema but not populated by coordinator. |
| `ToolCall` | Tool, operation, status, timestamps, input/output/error summaries | Defined by schema but not populated by coordinator. |
| `ErrorRecord` | Identifier code, message, timestamp, retryable flag | One record written for all runtime failure paths. |
| `ApprovalRecord` | Decision, actor, timestamp, note | Defined by schema but not populated by coordinator. |

### History consistency layers

```mermaid
flowchart TD
    J["Staged or finalized history"] --> S["JSON Schema validation"]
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

### Staged append and atomic finalization

`HistorySession` validates the empty history at initialization. With the bundled schema, each append validates the new node or hook entry, and finalization validates the newly computed execution summary. Loading a saved history checks the complete document and its consistency with the graph. Custom schemas receive full-document validation on updates because they can constrain multiple entries together.

One executor process owns each execution. Its writer starts `node-history.jsonl` with the initial history, then appends and flushes one line per completed node or hook before that branch advances. Resume reads complete lines. Finalization atomically writes `node-history.json` and then removes the staging file. If the export fails, the staged history remains available for retry.

Node wall-clock latency remains derivable from `started_at` and `completed_at`. `usage.model_latency_ms` records only provider-reported inference latency, while `usage.call_latency_ms` is the client-measured wall-clock duration of each model call (`on_llm_start` to `on_llm_end`), summed across all calls in the attempt. Persisted token categories can be combined with an external rate card during post-processing.

## Workspace data relationships

```mermaid
flowchart TD
    PP["Original policy package"] -->|load and validate| PG["PolicyGraph"]
    PP -->|byte snapshots| AU["workspace/audit"]
    GR["Graph resources"] -->|copy, reject symlinks| RS["workspace/resources"]
    RR["RunRequest"] -->|metadata and selected retention| RQ["workspace/request"]
    MT["package memory.json"] -->|replace one execution placeholder| MEM["workspace/memory.json + rendered memory.md"]
    GP["Bundled executor guidance"] --> EP["workspace/.agents/executor.md"]
    PG --> HM["History metadata"]
    PG --> CO["Coordinator routing"]
    RS --> AG["Current node agent"]
    RQ -->|bounded document tools| AG
    MEM <--> AG
    NH["workspace/node-history.jsonl"] -->|resume| CO
    NH -->|finalize| JSON["workspace/node-history.json"]
    AG -->|NodeResult| CO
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
