# Executor high-level architecture

## Purpose and design

The executor runs a validated policy workflow as a sequence of isolated node attempts. Deterministic Python code owns graph validation, scheduling, retry policy, routing, resume reconstruction, and finalized history. A Deep Agent is used only for the semantic work inside the current node.

The main design boundary is therefore:

- The model interprets evidence, updates shared working memory, and returns a bounded `NodeResult`.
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
| Hook boundary | `HookExecutor`, `Hook`, `GraphHook`, `NodeHook` | Own all four hook phases, lazy hook model resolution, dynamic loading, hook attempts, result application, and hook history. | Graph-node scheduling or routing. |

Checkpoint storage is shared by `NodeExecutor` and `HookExecutor`. The CLI and evaluator both use `executor.runtime.create_coordinator` to assemble these components with a supplied saver. They open SQLite through LangGraph's `SqliteSaver.from_conn_string` context manager, which closes the connection on every context exit, including construction and execution errors. Workspaces, models, and checkpoint lifetime remain caller-owned. Other callers can supply a different saver; the visualization uses an in-memory saver for each execution.

Node models use the `agent` default unless the workspace node sets `model_config` (`{model, alias}`; an omitted alias is the `agent` default's alias); hooks use their slot's overlay `model_config` (same shape; an omitted alias is the `hook` default's alias), else the `hook` default, unless the hook author passes `model_config=` to `invoke_deep_agent()` or `invoke_base_model()`. The coordinator resolves each node attempt's handle and hooks resolve theirs lazily, and each handle is kept through tool turns and retries.

## Policy package lifecycle

A policy package is a directory with the following shape:

```text
<policy-package>/
|-- graph.json                 required
|-- memory.json                required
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
    History->>Disk: start node-history.jsonl with empty history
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
|   |-- source-memory-template.md
|   |-- hooks/                 audited hook source snapshots when configured
|   `-- langgraph-checkpoints.sqlite        created when NodeExecutor opens it
|-- resources/
|   `-- <copied graph resources>
|-- request/
|   |-- request.json
|   `-- files/                 workspace retention only
|-- memory.json
|-- memory.md
`-- node-history.jsonl          during execution, node-history.json after finalization
```

| Path | Owner | Mutability during execution | Purpose |
| --- | --- | --- | --- |
| `.complete` | Workspace | Immutable | Exact completion sentinel for safe loading. |
| `.agents/executor.md` | Workspace | Immutable | Snapshot of stable runtime agent instructions. |
| `audit/source-*` | Workspace | Immutable | Byte-for-byte provenance snapshots checked on load. |
| `audit/langgraph-checkpoints.sqlite` | LangGraph checkpointer | Mutable | Raw per-attempt checkpoint state used to detect interrupted invocations. |
| `resources/` | Workspace | Read-only to agent | Reusable files copied from the graph package. |
| `request/request.json` | Workspace | Tool-mediated | Sanitized request text, the `copy_user_docs` flag chosen by the caller, and document metadata. |
| `request/files/` | Workspace | Tool-mediated | Request documents copied into the workspace only when `copy_user_docs=True`. |
| `memory.json` | Executor | Agent read-only | Shared working memory retained across nodes and retries. Agents change it only through the `memory` field of their structured result. |
| `memory.md` | Agent | Read/write | Shared working memory retained across nodes and retries. |
| `node-history.jsonl` | `HistorySession` | Append per node or hook | Temporary history used for resume. |
| `node-history.json` | `HistorySession` | Written at finalization | Completed history and aggregate usage. |

### Loading

`ExecutionWorkspace.load()` requires the original policy package to be loaded again. It verifies:

- The exact `.complete` content is present.
- Required workspace paths exist.
- History schema, execution ID, graph ID, graph version, graph hash, attempts, categories, and successful routes remain consistent.

Audit snapshots are retained for inspection but are not compared with the supplied package during load. Hook execution continues to load the audited hook source captured for the workspace.

Loading rebuilds the in-memory skill registry once from the policy package's canonical `skills/` directory.

## New execution flow

When configured by the overlay, `HookExecutor` completes `pre_run` before the coordinator selects the first graph node and completes `post_run` after the graph reaches any terminal status. A node's `pre_node` hook completes before its first attempt, and its `post_node` hook completes after it records a completed attempt and before routing advances. A completed hook is skipped on resume. A failed pre-run hook prevents graph execution; a failed post-run hook preserves the graph status while making the command fail.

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
        Coordinator->>Coordinator: resolve model handle (none for no_llm)
        Coordinator->>Executor: run_attempt(node, attempt, handle, user message)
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

`NodeExecutionSpec` resolves the graph node, graph-level guidance, node-level guidance, merged knowledge references, and merged skill names. Skill availability is checked against the workspace's initialized registry without rescanning the filesystem. An unknown node or unavailable skill becomes `missing_input` without invoking the agent.

### Prompt construction

The system prompt is the stable workspace copy of `prompt/executor.md` followed by a deterministic current-node instruction. The variable instruction contains node ID, category, attempt, graph prompt, optional additive guidance, result requirement, and allowed decide outcomes. It deliberately omits next-node IDs.

### Agent isolation

`NodeExecutor` reuses the checkpointer, workspace filesystem backend, executor prompt, and cached per-node resource layouts. It creates a fresh Deep Agent object for every attempt. The invocation thread ID is `<execution_id>:<node_id>:<attempt>`.

The harness disables the `execute` tool and general-purpose subagents. No explicit tools or subagents are passed to the agent. The response format is the Pydantic `NodeResult` model.

A hook subclass may run deterministic Python or call its inherited `invoke_deep_agent()` method. The base `Hook` creates its own Deep Agent with `HookResult` as the response format and read-only workspace permissions. Exact graph resources are selected with `resources`; selections are hook-authored and are not deduplicated. `include_request=True` adds bounded request-document tools. Requested skill names are looked up in the initialized workspace registry and mounted under `/skills`; already-created Python tools are passed directly. The invocation thread ID is `<execution_id>:<hook_id>:<attempt>`, where `hook_id` is the phase for graph hooks and `<phase>.<node_id>` for node hooks. `HookExecutor` owns hook execution and history; `NodeExecutor` remains limited to graph-node attempts.

### Result and routing

The coordinator parses `raw["structured_response"]` into `NodeResult`. A `structured_result` or `memory` sent as JSON object text (optionally followed by one stray `}`) is decoded first. A result containing reason code `missing_input` is classified as a missing-input failure before category validation.

For a successful result:

- `observe` requires evidence and prohibits a decision.
- `process` allows optional evidence and prohibits a decision.
- `decide` requires evidence and exactly one outcome declared by the node.
- `observe` and `process` route through the graph node's `next` list.
- `decide` routes through `branches[result.decision].next`.
- The graph validator guarantees that any successful route contains at most one next node.
- An empty route finishes the current entry path; the coordinator then starts the next entry node in declared order.

## Failure and control flow

| Failure source | Error code | Control action field | Agent invoked |
| --- | --- | --- | --- |
| Node specification or selected skill cannot be prepared | `broken_workspace` | `on_broken_workspace` | No |
| Agent reports `reason_codes` containing `missing_input` | `missing_input` | `on_missing_input` | Yes |
| Deep Agent invocation raises an ordinary exception | `invocation_error` | `on_error` | Yes |
| Invocation raises `provider.ProviderError` or a subclass | `provider_failure` | Fixed `fail`, regardless of graph controls | Yes |
| Structured response is absent, malformed, or invalid for the node category | `invalid_output` | `on_invalid_output` | Yes |
| Resume finds a raw checkpoint without finalized history | `interrupted` | `on_error` | Yes, in the interrupted attempt |

Each call site resolves its control field from the error code through `FAILURE_CONTROL_FIELDS`, so the two values cannot drift apart. Fields live under `control.control_action`, and all four accept the same action set.

`provider_failure` overrides `on_error` with `fail`: provider recovery is already finished, so the node must not restart it. The attempt and run become `failed`, with `retryable=false`. Resume preserves this terminal state even when attempts remain. Unmarked invocation errors retain their normal control behavior.

`retry` is effective only while `attempt < max_attempts`. An exhausted retry escalates to `needs_review`. Other actions produce `blocked`, `needs_review`, or `failed` on the first failure. Each attempt, including a retryable failure, is finalized in history before the loop proceeds.

Memory changes made by a failed attempt are not rolled back. A subsequent attempt reads the current `memory.json`.

`KeyboardInterrupt` and other `BaseException` subclasses are not converted into an invocation failure by `_run_current_node()`. This allows process interruption to leave raw checkpoints for resume detection.

## Resume architecture

Finalized history is replayed from the first declared entry node. The coordinator verifies exact schedule order in addition to the graph-aware validation performed when history is loaded.

Before replay, resume completes a missing configured pre-run hook only when graph node history is still empty. After rebuilding position, resume replays post-node hooks for every completed node entry so an unfinished one is retried. After replay establishes or reaches a terminal graph status, resume completes a missing post-run hook.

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
| Read | `resources`, all descendants, `memory.json` and its `memory.md` view, and current-node selected skill paths. Request documents are read through bounded tools. | `.agents`, `.complete`, `request`, `node-history.json`, and every other path including `audit`. |
| Write | Nothing. Memory changes travel on the structured result. | `.agents`, `.complete`, and every other path including resources, request, history, audit, and skills. |

During workspace initialization, every direct child of the policy package's `skills/` directory is validated as a safe skill directory containing a real `SKILL.md` file and saved in `ExecutionWorkspace.skills`. A composite backend mounts only the names selected by the current node beneath `/skills`; other available skills are not listed or routed.

`node-history.json` is the run's audit record, so no agent may read it. State that must travel between nodes goes through `memory.json`, written by the executor from a node's or a post-node hook's structured result. This keeps each node's finding independent of how earlier nodes phrased theirs, and keeps a node's cost independent of how late it runs.

Full model trajectories, including tool results such as document contents seen by the agent, are captured in history and audit backups (see [data model](data-model.md#usage-and-trajectory-detail)). This is safe only because inputs reaching the executor are already PII-masked upstream of this boundary; the executor itself introduces no new PII exposure by persisting them. A graph package that ever accepts unmasked documents must revisit this assumption before enabling trajectory tracking for it.

## Deterministic and model-mediated responsibilities

| Deterministic Python responsibility | Model-mediated responsibility |
| --- | --- |
| Graph, overlay, history, and output validation | Interpret node prompt and evidence. |
| Package and workspace identity | Read relevant input and prior finalized results. |
| Node/attempt selection | Use selected skill instructions. |
| Retry and terminal control | Update working memory. |
| Route selection from a validated outcome | Produce summary, evidence references, reason codes, and decision. |
| Atomic finalized-history persistence | Express uncertainty or missing input. |

## Current implementation boundaries

These points describe present behavior rather than intended future behavior:

- The CLI exposes `validate`, `run`, `resume`, and `inspect`, but not workspace initialization.
- Effective `knowledge_refs` are resolved into `NodeExecutionSpec`, but `NodeExecutor` does not independently fetch them. Knowledge must be present in copied graph resources or another bound resource.
- History fields `skill_calls`, `tool_calls`, and `approvals` are part of the schema, but the coordinator currently writes empty lists. It does not extract detailed call records from the Deep Agent response.
- Each finalized attempt stores one compact usage aggregate. Session usage is derived from finalized entries plus the running attempt, and wall-clock latency is derived from attempt timestamps.
- Nodes resolve provider handles from their overlay `model_config` (falling back to the `agent` default); hooks use the `hook` default. `agent_record` stores the handle's `ModelMetadata` once per attempt; any reasoning effort appears in its `parameters`.
- Raw LangGraph checkpoints record interruptions. The executor reconstructs scheduling state from staged or finalized history.
- The graph hash covers `graph.json` only. Audit snapshots preserve the original overlay, memory template, and hook sources for inspection without blocking workspace reload when package files change.
