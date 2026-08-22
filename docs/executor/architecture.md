# Executor high-level architecture

## Purpose and design

The executor runs a validated policy workflow as a sequence of isolated node attempts. Deterministic Python code owns graph validation, scheduling, retry policy, routing, resume reconstruction, and finalized history. A Deep Agent is used only for the semantic work inside the current node.

The main design boundary is therefore:

- The model interprets evidence and returns a bounded `NodeResult` with optional dynamic `state_updates`; the executor persists them.
- The coordinator decides whether that result is valid, which route follows, whether another attempt is allowed, and what is durably recorded.
- The model never chooses a next-node ID and cannot directly write the finalized history or audit state.

## Component view

```mermaid
flowchart LR
    CLI["CLI or Python caller"]
    PG["PolicyGraph"]
    WS["ExecutionWorkspace"]
    HC["HistorySession"]
    EC["ExecutionCoordinator"]
    NS["NodeExecutionSpec"]
    NE["NodeExecutor"]
    HE["HookExecutor"]
    HK["Configured Hook"]
    DA["Fresh Deep Agent per attempt"]
    VAL["Schema and semantic validation"]
    CFG["config/agents.toml"]
    PKG["Policy package"]
    STORE["Execution workspace files"]

    CLI --> PG
    CLI --> WS
    PKG --> PG
    PG --> VAL
    WS --> HC
    WS --> STORE
    WS --> EC
    CFG --> NE
    CFG --> HE
    EC --> NS
    NS --> PG
    NS --> WS
    EC --> NE
    EC --> HE
    HE --> HK
    NE --> DA
    DA --> STORE
    DA --> EC
    EC --> VAL
    EC --> HC
    HC --> STORE
```

## Architectural layers

| Layer | Main types | Responsibility | Does not own |
| --- | --- | --- | --- |
| Interface | `cli.py`, `__main__.py` | Parse commands, load graph/workspace, configure the durable executor, print JSON, convert expected failures to exit code 1. | Workspace creation, scheduling rules, semantic work. |
| Graph package | `PolicyGraph` | Load required package files, validate graph and optional overlay, compute graph hash, expose immutable-style copies and merged skill names. | Execution progress or mutable memory. |
| Workspace | `ExecutionWorkspace`, `HistorySession` | Validate and index package skills once, create/load the execution directory, snapshot graph resources, materialize request metadata and retained documents, initialize memory, and atomically persist finalized history. | Model reasoning or route selection. |
| Contracts | `NodeExecutionSpec`, `NodeResult`, validation functions | Resolve one node's effective inputs and enforce schema, topology, category, graph identity, and history invariants. | Agent invocation. |
| Coordination | `ExecutionCoordinator` | Run/resume loop, attempt numbering, error classification, control-policy application, deterministic routing, and terminal status. | Direct file access by the model. |
| Agent boundary | `NodeExecutor` | Create one fresh Deep Agent for each attempt with structured output, bounded filesystem permissions, skill mounts, and a caller-configured checkpointer. | Retry, routing, finalized history, or checkpoint storage selection. |
| Hook boundary | `HookExecutor`, `Hook` | Own both lifecycle phases, hook model resources, dynamic loading, hook attempts, result application, and hook history. | Graph-node scheduling or routing. |

Checkpoint storage is selected at the interface boundary and shared by `NodeExecutor` and `HookExecutor`. CLI executions use a SQLite saver for durable resume behavior. The visualization creates an in-memory saver for each execution so checkpoint state is session-local and never shared between runs.

## Policy package lifecycle

A policy package is a directory with the following shape:

```text
<policy-package>/
|-- graph.json                 required
|-- hooks/                     optional human-authored lifecycle code
|-- overlay.json               optional
`-- skills/                    optional directory
    `-- <skill-name>/
        `-- SKILL.md
```

`PolicyGraph.load()` resolves the package path and validates all present structural elements. `graph.json` is validated against JSON Schema and additional graph-aware rules. The canonical SHA-256 hash is calculated from sorted, compact JSON. An optional overlay must target both the graph ID and that exact hash.

The loaded `PolicyGraph` stores the source paths and in-memory documents. Node data returned to callers is deep-copied. Graph and overlay knowledge references are merged by `ref`; skill names are merged in graph-first order without duplicates.

## Workspace lifecycle

### Initialization

`ExecutionWorkspace.initialize()` is used directly by Python callers and the CLI `init` command.

```mermaid
sequenceDiagram
    participant Caller
    participant Graph as PolicyGraph
    participant Workspace as ExecutionWorkspace
    participant History as HistorySession
    participant Disk

    Caller->>Graph: load(policy_package)
    Graph->>Graph: validate graph and overlay
    Caller->>Workspace: initialize(graph, request)
    Workspace->>Workspace: validate and index package skills
    Workspace->>Workspace: generate UTC execution ID
    Workspace->>Disk: create policy/execution directory
    Workspace->>Disk: copy graph, overlay, and memory-template snapshots
    Workspace->>Disk: copy bundled executor prompt
    Workspace->>Disk: instantiate memory with execution ID
    Workspace->>Disk: copy graph resources and materialize the request
    Workspace->>History: initialize empty graph-bound history
    History->>Disk: atomically write node-history.json
    Workspace->>Disk: write .complete last
    Workspace-->>Caller: ExecutionWorkspace
```

The default location is `runtime/<policy_id>/<execution_id>`. A custom store root can be supplied. `ExecutionWorkspace` generates IDs as `exec_YYYYMMDD_HHMMSS` in UTC.

Initialization deliberately retains an incomplete workspace if a step fails. The `.complete` marker is written only after all required content and empty history are successfully created. A pre-existing complete or incomplete workspace is never overwritten.

### On-disk workspace

```text
<store-root>/<policy-id>/<execution-id>/
|-- .complete
|-- .agents/
|   `-- executor.md
|-- audit/
|   |-- source-graph.json
|   |-- source-overlay.json                 only when the package has an overlay
|   |-- hooks/                 audited hook source snapshots when configured
|   `-- langgraph-checkpoints.sqlite        created when NodeExecutor opens it
|-- resources/
|   `-- <copied graph resources>
|-- request/
|   |-- request.json
|   `-- files/                 workspace retention only
|-- runtime-state.json
|-- node-history.json
`-- model-calls.jsonl          created only when detailed tracing is enabled
```

| Path | Owner | Mutability during execution | Purpose |
| --- | --- | --- | --- |
| `.complete` | Workspace | Immutable | Exact completion sentinel for safe loading. |
| `.agents/executor.md` | Workspace | Immutable | Snapshot of stable runtime agent instructions. |
| `audit/source-*` | Workspace | Immutable | Byte-for-byte provenance snapshots checked on load. |
| `audit/langgraph-checkpoints.sqlite` | LangGraph checkpointer | Mutable | Raw per-attempt checkpoint state used to detect interrupted invocations. |
| `resources/` | Workspace | Read-only to agent | Reusable files copied from the graph package. |
| `request/request.json` | Workspace | Tool-mediated | Sanitized request text, the required `retain_documents` boolean, and document metadata. |
| `request/files/` | Workspace | Tool-mediated | Request documents retained only when workspace storage is selected. |
| `runtime-state.json` | Executor | Read/write | Dynamic JSON state plus validated `node_result.<node_id>` values injected into each node. |
| `node-history.json` | `HistorySession` | Append-only through atomic replacement | Finalized, validated attempt history and resume source of truth. |
| `model-calls.jsonl` | Executor diagnostics | Optional append-only file | Minimal per-call token and latency records keyed by `node_id`, `attempt`, and `call_index`. |

### Loading

`ExecutionWorkspace.load()` requires the original policy package to be loaded again. It verifies:

- The exact `.complete` content is present.
- Required workspace paths exist.
- History schema, execution ID, graph ID, graph version, graph hash, attempts, categories, and successful routes remain consistent.

Audit snapshots are retained for inspection but are not compared with the supplied package during load. Hook execution continues to load the audited hook source captured for the workspace.

Loading rebuilds the in-memory skill registry once from the policy package's canonical `skills/` directory.

## New execution flow

When configured by the overlay, `HookExecutor` completes `pre_run` before the coordinator selects the first graph node and completes `post_run` after the graph reaches any terminal status. A completed hook is skipped on resume. A failed pre-run hook prevents graph execution; a failed post-run hook preserves the graph status while making the command fail.

```mermaid
sequenceDiagram
    participant Coordinator as ExecutionCoordinator
    participant Spec as NodeExecutionSpec
    participant Executor as NodeExecutor
    participant Agent as Deep Agent
    participant Validator
    participant History as HistorySession

    Coordinator->>Coordinator: require empty history and select first entry node
    loop Until terminal status or all entry paths finish
        Coordinator->>Spec: resolve current node and effective skill names
        Spec->>Spec: check names against the initialized skill registry
        Coordinator->>Executor: run_attempt(node, attempt, user message)
        Executor->>Agent: create fresh agent and invoke with unique thread ID
        Agent-->>Coordinator: structured_response
        Coordinator->>Validator: parse NodeResult and validate node category
        alt Valid result
            Coordinator->>Coordinator: derive next node from graph only
            Coordinator->>History: append completed attempt atomically
            Coordinator->>Coordinator: advance route or next entry node
        else Missing input, invalid output, or invocation error
            Coordinator->>Coordinator: apply node control and max_attempts
            Coordinator->>History: append failed or terminal attempt atomically
        end
    end
```

### Node preparation

`NodeExecutionSpec` resolves the graph node, graph-level guidance, node-level guidance, optional output schema, merged knowledge references, and merged skill names. Skill availability is checked against the workspace's initialized registry without rescanning the filesystem. An unknown node or unavailable skill becomes `missing_input` without invoking the agent.

### Prompt construction

The system prompt is the stable workspace copy of `guidance/executor.md` followed by a deterministic current-node instruction. The variable instruction contains node ID, category, attempt, graph prompt, optional additive guidance, result requirement, optional JSON output contract, and allowed Decide outcomes. A retry also includes the previous validation error so the model can correct the new attempt. An `invalid_output` retry caused by a malformed final structured response and backed by an existing attempt checkpoint reuses that checkpoint, removes document, skill, and business tools, and asks the model to repair only the final `NodeResult`; successful side effects from the preceding attempt are therefore not replayed. A `tool_call_limit` failure still follows `on_invalid_output`, but starts a normal fresh attempt with its mapped tools because the required business operation may not have succeeded. It deliberately omits next-node IDs. The same output contract is enforced after native `NodeResult` parsing.

### Agent isolation

`NodeExecutor` reuses the checkpointer, workspace filesystem backend, executor prompt, and cached per-node resource layouts. It creates a fresh Deep Agent object for every attempt. A normal invocation thread ID is `<execution_id>:<node_id>:<attempt>`; an output-only repair invokes the fresh agent on the preceding attempt's thread so the validated tool results remain available without exposing the tools again.

The harness disables the `execute` tool and general-purpose subagents. Callers may provide an explicit `node_id → tool names` mapping; when present, each attempt receives only that node's mapped tools, while an unmapped node receives none. Each mapped business tool may run at most three times in one node attempt; a fourth call becomes an invalid-output failure and follows the node's existing retry control. A non-missing-input NodeResult is accepted only after every mapped business tool has at least one successful ToolMessage in that attempt; an error-only or omitted action becomes `tool_execution_incomplete`. Request-document tools are not included in either check because a request may legitimately require different document access patterns. No subagents are passed to the agent. A node-specific output schema is used as the structured response format when present; otherwise the Pydantic `NodeResult` model is used. OpenRouter receives a flat, node-specific Pydantic response model. Its tool arguments are validated against the complete node schema inside the agent loop, so malformed field placement produces a bounded corrective retry instead of an accepted partial dictionary. The Codex adapter represents tool arguments as direct JSON objects and derives a provider-compatible strict schema from each tool contract. Runtime validation still applies the complete original node schema, including constraints unsupported by the provider schema subset.

A hook subclass may run deterministic Python or call its inherited `invoke_agent()` method. The base `Hook` creates its own Deep Agent with `HookResult` as the response format and read-only workspace permissions. Exact graph resources are selected with `resources`; selections are hook-authored and are not deduplicated. `include_request=True` adds bounded request-document tools. Requested skill names are looked up in the initialized workspace registry and mounted under `/skills`; already-created Python tools are passed directly. `HookExecutor` owns lifecycle execution and history; `NodeExecutor` remains limited to graph-node attempts.

### Result and routing

The coordinator parses `raw["structured_response"]` into `NodeResult`. In batch execution, a result containing reason code `missing_input` is classified as a missing-input failure before category validation. In incremental conversation execution, the same result leaves the coordinator in `waiting` at the current node without finalizing history or consuming an attempt; the next conversation chunk resumes that node.

For a successful result:

- `observe` requires evidence and prohibits an outcome.
- `process` allows optional evidence and prohibits an outcome.
- `decide` requires evidence and exactly one outcome declared by the node.
- `observe` and `process` route through the graph node's `next` list.
- `decide` routes through `branches[result.outcome].next`.
- The graph validator guarantees that any successful route contains at most one next node.
- An empty route finishes the current entry path; the coordinator then starts the next entry node in declared order.

## Failure and control flow

| Failure source | Error code | Node control field | Agent invoked |
| --- | --- | --- | --- |
| Node specification or selected skill cannot be prepared | `missing_input` | `on_missing_input` | No |
| Agent reports `reason_codes` containing `missing_input` | `missing_input` | `on_missing_input` | Yes |
| Deep Agent invocation raises an ordinary exception | `invocation_error` | `on_error` | Yes |
| Provider returns malformed legacy string-form tool arguments | `invalid_output` | `on_invalid_output` | Yes |
| Structured response is absent, malformed, or invalid for the node category | `invalid_output` | `on_invalid_output` | Yes |
| Model exceeds a per-node business-tool call limit | `tool_call_limit` | `on_invalid_output` | Yes, as a normal attempt with tools available |
| Node returns a non-missing result without every mapped business tool succeeding | `tool_execution_incomplete` | `on_invalid_output` | Yes, as a normal attempt with tools available |
| Resume finds a raw checkpoint without finalized history | `interrupted` | `on_error` | Yes, in the interrupted attempt |

`retry` is effective only while `attempt < max_attempts`. An exhausted retry becomes terminal `failed`. Other actions produce `blocked`, `needs_review`, or `failed`. Each attempt, including a retryable failure, is finalized in history before the loop proceeds.

State updates are committed only after a node result validates. Failed attempts do not change `runtime-state.json`.

Incremental conversation execution starts with `start_conversation()`, accepts one new client/agent chunk through `advance_conversation()`, and closes with `finish_conversation()`. Each update advances through as many nodes as the accumulated conversation supports, then stops at the first node that reports `missing_input`. A new node receives the complete conversation so far; a waiting node receives only the new chunk on its existing attempt thread. The reported node is the current waiting node, or the last executed node when the graph has completed, allowing an exact expected-end-node comparison.

`KeyboardInterrupt` and other `BaseException` subclasses are not converted into an invocation failure by `_run_current_node()`. This allows process interruption to leave raw checkpoints for resume detection.

## Resume architecture

Finalized history is replayed from the first declared entry node. The coordinator verifies exact schedule order in addition to the graph-aware validation performed when history is loaded.

Before replay, resume completes a missing configured pre-run hook only when graph node history is still empty. After replay establishes or reaches a terminal graph status, resume completes a missing post-run hook.

```mermaid
flowchart TD
    A["Load complete workspace and graph-bound history"] --> B["Replay entries from first entry node"]
    B --> C{"Terminal state reconstructed?"}
    C -- Yes --> Z["Return terminal status"]
    C -- No --> D["Calculate next attempt for current node"]
    D --> E{"Raw checkpoint exists for that attempt?"}
    E -- No --> G["Run the calculated attempt"]
    E -- Yes --> F["Finalize interrupted failure using on_error"]
    F --> H{"Control is retry and attempts remain?"}
    H -- Yes --> G
    H -- No --> Z
    G --> I["Continue normal execution loop"]
    I --> Z
```

Resume behavior distinguishes three interruption windows:

| State found | Resume behavior |
| --- | --- |
| No finalized entry and no raw checkpoint for the calculated attempt | Re-run that same attempt number. |
| Raw checkpoint exists but no finalized entry | Append one `interrupted` failure for that attempt, then apply `on_error`. |
| Finalized history entry exists | Replay it and do not duplicate it, even if raw checkpoint data also exists. |

History after a terminal attempt is rejected during coordinator reconstruction.

## Trust and permission boundaries

The agent receives virtual filesystem access through a backend rooted at the workspace. Permissions are evaluated in ordered allow/deny rules.

| Operation | Allowed | Explicitly denied |
| --- | --- | --- |
| Read | `resources`, all descendants, `node-history.json`, and current-node selected skill paths. Runtime state is injected by the executor; request documents use bounded tools. | `.agents`, `.complete`, `runtime-state.json`, `request`, and every other path including `audit`. |
| Write | None. | Every workspace path. State changes are returned through `NodeResult.state_updates`. |

During workspace initialization, every direct child of the policy package's `skills/` directory is validated as a safe skill directory containing a real `SKILL.md` file and saved in `ExecutionWorkspace.skills`. A composite backend mounts only the names selected by the current node beneath `/skills`; other available skills are not listed or routed.

## Deterministic and model-mediated responsibilities

| Deterministic Python responsibility | Model-mediated responsibility |
| --- | --- |
| Graph, overlay, history, and output validation | Interpret node prompt and evidence. |
| Package and workspace identity | Read relevant input and prior finalized results. |
| Node/attempt selection | Use selected skill instructions. |
| Retry and terminal control | Persist runtime state directly. |
| Route selection from a validated outcome | Produce summary, evidence references, reason codes, and decide outcome. |
| Atomic finalized-history persistence | Express uncertainty or missing input. |

## Current implementation boundaries

These points describe present behavior rather than intended future behavior:

- The CLI exposes `validate`, `run`, `resume`, and `inspect`, but not workspace initialization.
- Effective `knowledge_refs` are resolved into `NodeExecutionSpec`, but `NodeExecutor` does not independently fetch them. Knowledge must be present in copied graph resources or another bound resource.
- Tool callbacks contribute only per-name counts to `usage.tool_call_counts`; payloads are not retained.
- Each finalized attempt stores one compact usage aggregate, including model- and tool-call counts. Session usage is derived from finalized entries plus the running attempt, and wall-clock latency is derived from attempt timestamps.
- Detailed model-call recording is disabled by default. `run` and `resume` accept `--record-model-calls`, which appends minimal successful-call usage records to `model-calls.jsonl`; resume appends only calls made during that invocation.
- `agent_record` stores the configured provider, model, and reasoning effort independently from detailed tracing.
- Raw LangGraph checkpoints are audit/interruption state, not the scheduling source of truth. Finalized `node-history.json` controls reconstruction.
- The graph hash covers `graph.json` only. Audit snapshots preserve the original overlay and hook sources for inspection without blocking workspace reload when package files change.
