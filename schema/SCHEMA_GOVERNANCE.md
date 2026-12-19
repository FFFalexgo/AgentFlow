# Policy Workflow Schema Governance

## Purpose

This document defines how the policy graph, overlay, memory, and node history work together. Each artifact has one responsibility and one owner so that policy control, working information, and execution audit records remain separate.

## Governed artifacts

| Artifact | Format | Owner | Responsibility |
| --- | --- | --- | --- |
| Policy graph | JSON | Policy author and graph compiler | Defines approved nodes, instructions, resources, controls, and deterministic routing |
| Overlay | JSON | Human policy owner | Adds optional guidance, lifecycle hooks, knowledge references, and skills without changing graph control flow |
| Memory | Markdown | Policy-to-graph generator, human reviewer, and node agents | Holds policy-derived predefined values and agent working information |
| Node history | JSON | Deterministic executor | Records every finalized lifecycle-hook and graph-node attempt |

The executable contracts and supporting examples are:

- [`graph.schema.json`](graph.schema.json), [`graph.example.json`](graph.example.json), and [`GRAPH_SCHEMA.md`](GRAPH_SCHEMA.md)
- [`overlay.schema.json`](overlay.schema.json), [`overlay.example.json`](overlay.example.json), and [`OVERLAY_SCHEMA.md`](OVERLAY_SCHEMA.md)
- [`memory.template.md`](memory.template.md), [`memory.example.md`](memory.example.md), and [`MEMORY.md`](MEMORY.md)
- [`node-history.schema.json`](node-history.schema.json), [`node-history.example.json`](node-history.example.json), and [`NODE_HISTORY_SCHEMA.md`](NODE_HISTORY_SCHEMA.md)

Schema definitions, examples, documentation, validators, and executor behavior must remain synchronized.

## Runtime layout

Each graph execution receives an isolated runtime directory:

```text
runtime/
└── <policy_id>/
    └── <execution_id>/
        ├── .complete
        ├── .agents/
        │   └── executor.md
        ├── memory.json
        ├── memory.md
        ├── node-history.json
        ├── resources/
        ├── request/
        │   ├── request.json
        │   └── files/  # only for workspace-retained documents
        └── audit/
            ├── source-graph.json
            ├── source-memory-template.md
            └── source-overlay.json  # only when an overlay is used
```

The policy directory uses the stable `policy_id`, not the policy name or version. The graph version is already recorded in `audit/source-graph.json` and `node-history.json`, so including it in the directory name would duplicate metadata and split executions of the same policy across version-specific folders.

Files under `audit/` are immutable byte-preserved snapshots of graph control sources. Workspace `resources/` is the authoritative copied graph-resource tree for the execution. `request/request.json` contains sanitized one-time request metadata; `request/files/` exists only for workspace-retained document contents. Root `memory.json` is initialized from the audited template and is the only writable working copy; root `memory.md` is a rendered view of it, rewritten in full on every change and never read back.

`.complete` is written last after all workspace content is created and validated. A missing or invalid marker identifies an incomplete workspace that cannot be loaded.

`memory.json` is shared by the node and hook agents participating in that execution. `node-history.json` is maintained only by the deterministic executor. Deep Agents may retain its own checkpoints and scheduling data outside these governed artifacts.

Memory and history are not shared across executions. Any cross-execution or long-term memory requires a separate contract.

## Ownership boundaries

| Content | Authoritative owner | Mutation rule |
| --- | --- | --- |
| Graph structure and routing | Approved graph | Immutable during execution |
| Graph node prompts and result requirements | Approved graph | Immutable during execution |
| Overlay guidance, knowledge references, and skill names | Approved overlay | Immutable during execution |
| Memory metadata | Executor | Initialized once and read only to agents |
| Predefined variable names, definitions, scopes, scope kinds, and types | Policy-to-graph generator and human reviewer | Read only to agents |
| Predefined variable values | Node agents | May be assigned and revised during execution |
| Variable notes | Node agents | Execution-time observations; may be replaced during execution |
| Agent-created structured variables | Node agents | May be created and revised under Agent working memory |
| Free-form working material | Node agents | Appended under Agent working memory; never replaced |
| Attempt records and selected routes | Executor | Append only |

An artifact must not duplicate another artifact’s responsibility. In particular, memory is not an audit log, node history is not agent working memory, and an overlay is not a second graph.

## Policy graph governance

The graph is the immutable source-grounded control contract. It identifies the approved policy sources, optional review segments, entry nodes, executable node contracts, operational controls, and successful routes. Segments group related nodes for traceability but do not define execution order.

Every node has one category:

| Category | Responsibility | Routing form |
| --- | --- | --- |
| `observe` | Acquire facts or evidence | Direct `next` node-ID array |
| `process` | Transform information or perform an operation | Direct `next` node-ID array |
| `decide` | Select one bounded semantic outcome | Outcome-keyed `branches`, each containing its own `next` node-ID array |

The node agent returns a semantic result. For a Decide node, the result’s `decision` must match one declared branch key. The executor, not the model, copies the corresponding `next` array and schedules those node IDs.

Graph revisions require a new graph version and graph hash. An execution remains pinned to the exact graph with which it started.

## Overlay governance

An overlay is optional human-authored context for one exact graph. Its target includes the graph identity and graph hash so that guidance cannot silently drift onto a different executable contract.

An overlay may add:

- graph-level guidance;
- pre-run and post-run lifecycle hooks;
- node-level guidance;
- immutable knowledge references;
- skill names; and
- a node output schema constraining the structured result.

An overlay may not change node categories, prompts, result requirements, controls, branches, routes, entry nodes, policy sources, or the source memory template. A lifecycle hook may request changes to the execution's working memory through its validated result.

Overlay composition is deterministic:

1. Load and validate the approved graph.
2. Verify that the overlay target matches the exact graph.
3. Validate every overlaid node ID and referenced resource.
4. Append the approved guidance, knowledge references, and skill names to the resolved input for each node agent without replacing graph content.
5. Preserve the graph as the sole source of routing and control behavior.

An overlay revision requires a new overlay version. The executor must retain the overlay identity and version in execution provenance when an overlay is used.

## Memory governance

The executor creates `memory.json` from the approved policy-derived template at the start of each execution, validating it then so a malformed template fails at initialization, and injects the document into each agent prompt. Agents have no tool that writes memory.

Predefined variables use a consistent Markdown shape:

```markdown
### `<canonical_variable_name>`

Definition: <meaning and unit>

Scope: <the concrete document or subject the value is keyed by>

Scope kind: <Execution, Document, or Subject>

Type: <dict, list, str, int, float, or bool>

Value:

<value>
```

For repeating values, `Values` contains one entry for each identifier in the declared scope kind. The variable name, definition, scope, and scope kind are human-defined and must not be changed by an agent. The scope kind states the indexing dimension (`Execution`, `Document`, or `Subject`) and the scope names the concrete document or subject the value is keyed by, never a restatement of the dimension. The agent assigns or revises only the value area and the optional note.

Information that does not semantically match a predefined variable belongs under `Agent working memory`. When that information should be reusable as a structured variable, the agent should give it a canonical name, definition, scope kind, and value using the same shape as a predefined variable. It remains agent-owned and does not become a predefined variable automatically.

A value a later node reads must be a variable. Free-form prose is appended rather than replaced, and is not addressable, so a later node cannot retrieve one field from it and must re-read the source instead. Prose is for run-level context; an observation about one variable belongs in that variable's note.

Agents resolve variables by their definitions and scopes, not name similarity alone. Material ambiguity must be reported through the semantic result or an authorized human interaction rather than silently assigned.

Memory is intentionally interpreted semantically. The executor does not require a Markdown or YAML parser to extract variable values.

## Node-history governance

Node history is one flat append-only sequence of finalized attempts. The pair of node ID and one-based attempt number identifies each attempt within an execution.

Every attempt is recorded independently:

```text
check_ei_cap attempt 1 -> failed    -> next_nodes []
check_ei_cap attempt 2 -> completed -> next_nodes ["prepare_review_note"]
```

A failed attempt is appended before a retry begins and is never replaced by the later result. Only a completed attempt may contain selected downstream nodes. The executor determines retries from the node control settings, failure type, and current attempt number.

Edits made directly to memory before a failed graph-node attempt remain available to the retry. Graph-node entries do not copy or version the complete memory file, but a graph-node entry retains the validated memory delta its result requested when present. A lifecycle-hook entry retains its validated `HookResult`, including the same kind of memory delta when present. Neither a node nor a hook may replace the memory document wholesale, so a recorded attempt cannot remove a predefined variable the graph declared.

Agents do not write node history. If an executor agent needs prior attempt information, the runtime may expose a read-only history tool through that executor's shared guidance or configuration.

## Execution sequence

The executor follows this order for one execution:

1. Load and validate the policy graph package as one `PolicyGraph`.
2. Create the final `runtime/<policy_id>/<execution_id>/` directory directly.
3. Copy graph, optional overlay, and memory template to audit-only names.
4. Initialize root `memory.json` with its rendered `memory.md` view, copied graph resources, typed request material, runtime guidance, and the empty node-history document.
5. Write `.complete` after all workspace files are created and validated.
6. Schedule the graph entry nodes.
7. Resolve the active node instructions, result requirement, policy references, overlay context, skills, tools, and shared memory.
8. Invoke the bounded Deep Agent for the node attempt.
9. Validate the semantic result and execution records.
10. For a valid result, select downstream node IDs deterministically from the graph.
11. Append the finalized attempt to node history.
12. Retry, schedule the selected nodes, request review, or stop according to the graph control settings.

Workspace initialization does not use a staging directory. A failure leaves the final incomplete directory intact without a valid `.complete` marker so its contents can be inspected. Atomic temporary-file replacement remains required for updates to an existing valid `node-history.json`.

The executor must append an attempt before beginning its retry or scheduling its downstream nodes.

## Metadata hashes

Only hashes required to bind runtime artifacts are retained:

| Metadata hash | Purpose |
| --- | --- |
| Overlay target graph hash | Binds an overlay to the graph it was written for |
| Node-history graph hash | Identifies the graph used for an execution |

Graph-generation prompts, source bundles, policy references, knowledge, skills, responses, and skill-call records do not carry or validate hashes. Their stable identifiers and versions are used directly.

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
| Add or clarify a predefined working variable | Memory template |
| Change attempt audit structure | Node-history schema |
| Change scheduling, checkpointing, or executor tooling | Executor implementation and configuration |

Every material schema revision requires synchronized documentation, examples, validators, and migration treatment for persisted artifacts that remain in use. A change must not be hidden in an overlay, agent prompt, or runtime convention when it belongs in an authoritative contract.
