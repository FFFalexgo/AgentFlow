# Policy Workflow Schema Governance

## Purpose

This document defines how the policy graph, overlay, Markdown memory, and node history work together. Each artifact has one responsibility and one owner so that policy control, working information, and execution audit records remain separate.

## Governed artifacts

| Artifact | Format | Owner | Responsibility |
| --- | --- | --- | --- |
| Policy graph | JSON | Policy author and graph compiler | Defines approved nodes, instructions, resources, controls, and deterministic routing |
| Overlay | JSON | Human policy owner | Adds optional guidance, knowledge references, and skills without changing graph control flow |
| Markdown memory | Markdown | Human template author and node agents | Holds per-execution predefined values and agent working information |
| Node history | JSON | Deterministic executor | Records every finalized node attempt and the route selected after a successful result |

The executable contracts and supporting examples are:

- [`graph.schema.json`](graph.schema.json), [`graph.example.json`](graph.example.json), and [`GRAPH_SCHEMA.md`](GRAPH_SCHEMA.md)
- [`overlay.schema.json`](overlay.schema.json), [`overlay.example.json`](overlay.example.json), and [`OVERLAY_SCHEMA.md`](OVERLAY_SCHEMA.md)
- [`markdown-memory.template.md`](markdown-memory.template.md), [`markdown-memory.example.md`](markdown-memory.example.md), and [`MARKDOWN_MEMORY.md`](MARKDOWN_MEMORY.md)
- [`node-history.schema.json`](node-history.schema.json), [`node-history.example.json`](node-history.example.json), and [`NODE_HISTORY_SCHEMA.md`](NODE_HISTORY_SCHEMA.md)

Schema definitions, examples, documentation, validators, and executor behavior must remain synchronized.

## Runtime layout

Each graph execution receives an isolated runtime directory:

```text
runtime/
└── <policy_id>/
    └── <execution_id>/
        ├── graph.json
        ├── overlay.json          # only when an overlay is used
        ├── MEMORY.md
        └── node-history.json
```

The policy directory uses the stable `policy_id`, not the policy name or version. The graph version is already recorded in `graph.json` and `node-history.json`, so including it in the directory name would duplicate metadata and split executions of the same policy across version-specific folders.

`graph.json` is an immutable copy of the exact graph used for the execution. `overlay.json` is an immutable copy of the exact overlay when one is used. Keeping these small input artifacts with the run makes the execution self-contained and reviewable even if an external artifact location later changes.

`MEMORY.md` is shared by the node agents participating in that execution. `node-history.json` is maintained only by the deterministic executor. Deep Agents may retain its own checkpoints and scheduling data outside these governed artifacts.

Memory and history are not shared across executions. Any cross-execution or long-term memory requires a separate contract.

## Ownership boundaries

| Content | Authoritative owner | Mutation rule |
| --- | --- | --- |
| Graph structure and routing | Approved graph | Immutable during execution |
| Graph node prompts and result requirements | Approved graph | Immutable during execution |
| Overlay guidance and resource bindings | Approved overlay | Immutable during execution |
| Markdown metadata | Executor | Initialized once and read only to agents |
| Predefined variable names, definitions, and scopes | Human memory-template author | Read only to agents |
| Predefined variable values | Node agents | May be assigned and revised during execution |
| Agent-created structured variables | Node agents | May be created and revised under Agent working memory |
| Free-form working material | Node agents | May be created and revised under Agent working memory |
| Attempt records and selected routes | Executor | Append only |

An artifact must not duplicate another artifact’s responsibility. In particular, Markdown memory is not an audit log, node history is not agent working memory, and an overlay is not a second graph.

## Policy graph governance

The graph is the immutable source-grounded control contract. It identifies the approved policy sources, optional review segments, entry nodes, executable node contracts, operational controls, and successful routes. Segments group related nodes for traceability but do not define execution order.

Every node has one category:

| Category | Responsibility | Routing form |
| --- | --- | --- |
| `observe` | Acquire facts or evidence | Direct `next` node-ID array |
| `process` | Transform information or perform an operation | Direct `next` node-ID array |
| `decide` | Select one bounded semantic outcome | Outcome-keyed `branches`, each containing its own `next` node-ID array |

The node agent returns a semantic result. For a Decide node, the result’s `outcome` must match one declared branch key. The executor, not the model, copies the corresponding `next` array and schedules those node IDs.

Graph revisions require a new graph version and graph hash. An execution remains pinned to the exact graph with which it started.

## Overlay governance

An overlay is optional human-authored context for one exact graph. Its target includes the graph identity and graph hash so that guidance cannot silently drift onto a different executable contract.

An overlay may add:

- graph-level guidance;
- node-level guidance;
- immutable knowledge references; and
- skill bindings.

An overlay may not change node categories, prompts, result requirements, controls, branches, routes, entry nodes, policy sources, or Markdown memory. If any of those need to change, the graph or memory template must be revised directly through its own review process.

Overlay composition is deterministic:

1. Load and validate the approved graph.
2. Verify that the overlay target matches the exact graph.
3. Validate every overlaid node ID and referenced resource.
4. Append the approved guidance and resource bindings to the resolved input for each node agent without replacing graph content.
5. Preserve the graph as the sole source of routing and control behavior.

An overlay revision requires a new overlay version. The executor must retain the overlay identity and version in execution provenance when an overlay is used.

## Markdown memory governance

The executor creates `MEMORY.md` from an approved template at the start of each execution and mounts it through the Deep Agents memory backend.

Predefined variables use a consistent Markdown shape:

```markdown
### `<canonical_variable_name>`

Definition: <meaning and unit>

Scope: <execution, subject ID, document ID, or another named indexing scope>

Value:

<value>
```

For repeating values, `Values` contains one entry for each identifier in the declared scope. The variable name, definition, and scope are human-defined and must not be changed by an agent. The agent assigns or revises only the value area.

Information that does not semantically match a predefined variable belongs under `Agent working memory`. When that information should be reusable as a structured variable, the agent should give it a canonical name, definition, scope, and value using the same shape as a predefined variable. It remains agent-owned and does not become a predefined variable automatically.

Agents resolve variables by their definitions and scopes, not name similarity alone. Material ambiguity must be reported through the semantic result or an authorized human interaction rather than silently assigned.

Markdown memory is intentionally interpreted semantically. The executor does not require a Markdown or YAML parser to extract variable values.

## Node-history governance

Node history is one flat append-only sequence of finalized attempts. The pair of node ID and one-based attempt number identifies each attempt within an execution.

Every attempt is recorded independently:

```text
check_ei_cap attempt 1 -> failed    -> next_nodes []
check_ei_cap attempt 2 -> completed -> next_nodes ["prepare_review_note"]
```

A failed attempt is appended before a retry begins and is never replaced by the later result. Only a completed attempt may contain selected downstream nodes. The executor determines retries from the node control settings, failure type, and current attempt number.

Edits made directly to Markdown memory before a failed attempt remain available to the retry. Node history records the attempt outcome but does not copy or version the complete memory file.

Agents do not write node history. If an executor agent needs prior attempt information, the runtime may expose a read-only history tool through that executor’s `AGENTS.md` or configuration.

## Execution sequence

The executor follows this order for one execution:

1. Load and validate the exact graph.
2. Load and validate an optional overlay against that graph.
3. Create `runtime/<policy_id>/<execution_id>/` and copy the exact graph and optional overlay into it.
4. Initialize `MEMORY.md` and the empty node-history document.
5. Schedule the graph entry nodes.
6. Resolve the active node instructions, result requirement, policy references, overlay context, skills, tools, and shared Markdown memory.
7. Invoke the bounded Deep Agent for the node attempt.
8. Validate the semantic result and execution records.
9. For a valid result, select downstream node IDs deterministically from the graph.
10. Append the finalized attempt to node history.
11. Retry, schedule the selected nodes, request review, or stop according to the graph control settings.

The executor must append an attempt before beginning its retry or scheduling its downstream nodes.

## Metadata hashes

Hashes are retained only in metadata:

| Metadata hash | Purpose |
| --- | --- |
| Graph-generation prompt hash | Identifies the prompt used to generate the graph |
| Source-bundle hash | Identifies the source bundle used during graph generation |
| Overlay target graph hash | Binds an overlay to the graph it was written for |
| Node-history graph hash | Identifies the graph used for an execution |

Policy, knowledge, skill, prompt, response, and skill-call records do not carry or validate their own hashes. Their stable references and versions are used directly.

## Validation layers

Validation has three complementary layers:

### Structural validation

JSON Schema validates artifact shape, required fields, primitive formats, enumerations, and closed-object boundaries.

### Graph-aware validation

Deterministic validators confirm cross-reference and execution invariants that standalone JSON Schema cannot express, including:

- entry nodes and route targets exist;
- segment IDs are unique and segment node assignments are complete when segments are present;
- every node is reachable;
- the graph satisfies its acyclicity requirement;
- policy, knowledge, and skill references can be resolved;
- Decide outcomes and branches agree;
- overlay targets and node IDs match the exact graph;
- node-history categories and selected routes match the graph;
- attempt numbers increase without gaps and respect retry limits; and
- non-completed attempts contain no downstream routes.

### Semantic review

Human or model-assisted review confirms meaning that cannot be established structurally, including:

- graph behavior remains faithful to policy sources;
- prompts and result requirements express the intended operation;
- overlay guidance clarifies rather than changes approved behavior;
- predefined memory definitions and scopes are unambiguous;
- recorded values semantically match their variables; and
- agent-created variables do not duplicate an existing definition under a different name.

## Change governance

Changes are reviewed according to the artifact whose responsibility they affect:

| Intended change | Artifact to revise |
| --- | --- |
| Add, remove, or alter executable behavior or routing | Policy graph |
| Add optional human guidance or approved resources | Overlay |
| Add or clarify a predefined working variable | Markdown memory template |
| Change attempt audit structure | Node-history schema |
| Change scheduling, checkpointing, or executor tooling | Executor implementation and configuration |

Every material schema revision requires synchronized documentation, examples, validators, and migration treatment for persisted artifacts that remain in use. A change must not be hidden in an overlay, agent prompt, or runtime convention when it belongs in an authoritative contract.
