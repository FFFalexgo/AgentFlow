# Executor module and script reference

## Reading this reference

Each table describes the current implementation rather than a proposed API. “Output” includes return values, mutations, files, and raised domain errors. Private helpers are included where they carry important behavior.

## `src/executor/__init__.py`

This module contains only the package docstring. Callers import APIs from their defining modules so graph and validation use does not load the agent, AWS, or LangGraph runtime dependencies.

## `src/executor/__main__.py`

This is the `python -m executor` entry point. It contains no classes.

| Operation | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| Import `main` and raise `SystemExit(main())` | Process arguments from `sys.argv` through `cli.main()` | Process exit code 0 or 1 | Makes the package directly executable as a module. |

## `src/executor/cli.py`

The CLI loads `PolicyGraph` and `ExecutionWorkspace` and constructs its configured AWS models. Its `_coordinator(workspace, checkpointer)` delegates assembly to `create_coordinator`. The `run` and `resume` handlers manage checkpoint resources with LangGraph's `SqliteSaver.from_conn_string` context manager.

### Classes

No classes are defined. `argparse.ArgumentParser` and `argparse.Namespace` are used as standard-library types.

### Functions

| Function | Input | Output or side effect | Why and where needed |
| --- | --- | --- | --- |
| `build_parser()` | None | Configured parser with `validate`, `run`, `resume`, and `inspect` subcommands | Central command definition used by `main()`. |
| `main(argv=None)` | Optional argument sequence; defaults to process arguments | Integer exit code; prints expected `OSError`, `RuntimeError`, or `ValueError` failures to stderr | Stable CLI boundary and testable entry point. |
| `_validate(arguments)` | `policy_package` path | Loads package and prints graph/package identity plus `status: valid` | Offline package validation. |
| `_run(arguments)` | Workspace and policy-package arguments | Runs coordinator and prints final execution status as JSON | Starts a workspace that has empty finalized history. |
| `_resume(arguments)` | Same inputs as `_run` | Resumes coordinator and prints reconstructed/final status | Continues an existing workspace. |
| `_inspect(arguments)` | Same workspace-loading inputs | Prints the validated finalized history document | Readable execution inspection without exposing raw checkpoints. |
| `_load_workspace(arguments)` | Parsed workspace and package | `ExecutionWorkspace` | Shared load path for run/resume/inspect. The execution ID is inferred from the workspace directory name. |
| `_coordinator(workspace, checkpointer)` | Loaded workspace and open SQLite saver | `ExecutionCoordinator` | Loads model IDs, tracking, AWS client/models, and delegates assembly to `create_coordinator`. |
| `_print_status(command, workspace, status)` | Command name, workspace, execution status | JSON to stdout | Stable machine-readable run/resume response. |
| `_print_json(document)` | Mapping | Sorted, indented UTF-8 JSON to stdout | Common deterministic presentation. |

The CLI `init` command and Python callers create workspaces through `ExecutionWorkspace.initialize()` before `run`.

## `src/executor/graph.py`

This module owns the immutable-style policy package lifecycle.

### Classes

| Class | Responsibility | Construction input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `PolicyGraph` | Hold one validated graph, optional overlay, canonical identity, and source paths. Return copies of mutable node/reference data. | Normally `PolicyGraph.load(package_root, graph_schema_path, overlay_schema_path)` | Frozen slotted dataclass containing graph documents, paths, hash, and optional overlay | Shared authoritative graph view used by workspace, node preparation, history validation, and routing. |

### `PolicyGraph` operations

| Operation | Input | Output | Consumer |
| --- | --- | --- | --- |
| `load()` | Package directory and optional schema paths | Validated `PolicyGraph`; raises `ValueError` or validation errors | CLI and Python callers. |
| Identity properties | None | `policy_id`, `graph_id`, `graph_version`, canonical `graph_hash` | Workspace layout, history identity, status output. |
| Source-path properties | None | Package, graph, memory-template, default skills, and optional overlay paths | Workspace initialization and audit capture. |
| `entry_nodes` | None | Immutable tuple in declared order | Coordinator scheduling. |
| `graph_hooks`, `node_hooks(node_id)`, `hook_class(phase, node_id=None)`, `hook_source_paths()` | Optional overlay hooks | Copied class-reference mappings, one resolved reference, and every validated package source path | Workspace snapshots and hook loading. |
| `node_local_tools(node_id)`, `node_mcp_tools(node_id)`, `tool_source_paths()`, `local_tool_references()`, `mcp_tool_references()` | Optional overlay node `local_tools` and `mcp_tools` | Copied reference tuple for one node; every validated package local-tool source path (local only); every distinct local or MCP reference in the overlay | Workspace snapshots, the manifest's `sources.tools` (paths), `sources.local_tools` and `sources.mcp_tools` (references), and per-node tool loading in `NodeExecutor`. |
| `graph_guidance`, `node_guidance(node_id)` | Optional node ID | Overlay guidance or empty string | Prompt assembly through `NodeExecutionSpec`. |
| `node(node_id)` | Node ID | Deep copy of node dictionary | Coordinator, node specification, graph-aware history validation. |
| `knowledge_refs(node_id)` | Node ID | Merged copied list, graph first | `NodeExecutionSpec`. |
| `skill_names(node_id)` | Node ID | Merged name list, graph first | Workspace-registry lookup and agent resource mounting. |

### Helper

| Helper | Input | Output | Purpose |
| --- | --- | --- | --- |
| `_merge_references()` | Graph and overlay lists of `{ref: ...}` objects | New list deduplicated by first occurrence of `ref` | Implements additive overlay semantics without mutating either source document. |

## `src/executor/workspace.py`

This module is the aggregate root for durable execution state and the initialized skill registry.

### Classes

| Class | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `WorkspaceError` | Domain error for unsafe, incomplete, inconsistent, or unresolvable workspace state. | Error message | `ValueError` subtype | Lets CLI and callers distinguish expected workspace failures. |
| `ExecutionWorkspace` | Create/load one complete workspace and expose canonical paths plus graph, history, and the validated skill registry. | Execution ID, root, `PolicyGraph`, `HistorySession`, and initialized skills | Slotted mutable dataclass aggregate | Single object passed to coordinator, node specification, and agent boundary. |

### `ExecutionWorkspace` operations

| Operation | Input | Output or side effect | Why and where needed |
| --- | --- | --- | --- |
| Path properties | None | Paths for agents, prompt, audit, checkpoints, memory, history, resources, request metadata/files, and marker | Avoids duplicated path construction across runtime layers. |
| `initialize()` | Graph, `RunRequest`, and optional store root | Validates package skills once, generates an execution ID, creates workspace, history, audit/resource snapshots, request material, memory, prompt, marker; returns aggregate | One-time preparation of a new isolated execution. |
| `load()` | Workspace root, original graph, and optional resupplied ephemeral request | Rebuilds the validated skill registry once and returns an aggregate over existing files | Required before run/resume/inspect. |
| `list_resources()` / `read_resource()` | Normalized relative resource paths | Bounded workspace resource metadata or bytes | Reviewed deterministic-hook boundary. |
| `list_request_documents()` / `read_request_document()` | Current request documents and a logical reference | Sanitized metadata or complete bytes | Convenient deterministic-hook access that rejects unavailable ephemeral documents. |
| `_has_complete_marker(root)` | Workspace root | Boolean | Distinguishes complete from retained incomplete workspaces. |

### Helpers

| Helper | Input | Output or behavior | Purpose |
| --- | --- | --- | --- |
| `_materialize_request()` | Typed request and request directory | Sanitized metadata plus copied request documents | Materializes request files when `request.copy_user_docs` is `True`. |
| `_write_request_record_only()` | Typed request and request directory | Sanitized metadata only, documents left as given | Records an unretained request without copying document bytes. |
| `_reference_request()` | Typed request | Documents unchanged, referencing their source paths | Used for `copy_graph_files=False`; requires path-backed documents. |
| `_initialize_skills()` | Canonical package `skills/` directory | Name-to-directory mapping | Validates each skill once and constructs the workspace registry. |

Important outputs of `initialize()` include an empty graph-bound history and `.complete` written last. On failure, the exact incomplete directory is retained for inspection.

## `src/executor/tool/`

This package loads overlay tool references and gives every policy-package, MCP, and executor tool a shared, bounded failure boundary. `tool_utils.py` holds the shared mechanisms, `local_tool.py` loads overlay `local_tools`, and `mcp_tool.py` loads overlay `mcp_tools`.

| API | Responsibility | Why and where needed |
| --- | --- | --- |
| `ToolLoadError` (`tool_utils`) | Report an overlay tool reference that cannot be loaded. | `ValueError` subtype raised by `load_local_tools()`/`load_mcp_tools()` and translated to `AgentConfigurationError` in `node_executor.load_node_tools()`. |
| `ToolRecoverableException` | Signal a tool-logic failure the model can self-correct within the same attempt. | Caught by `_tool_error_boundary` and returned as an `ERROR: ...` string result instead of propagating out of `agent.invoke()`. Used by `request.py`'s document lookup and bounds checks. |
| `ToolNonRecoverableException` | Signal a tool-logic failure that is a bug rather than something the model can fix by retrying. | Left uncaught by the error boundary so it fails the attempt; used by `request.py`'s document/request validation and by `with_output_schema()` on a schema mismatch. |
| `robust_tool(name, *, output_model=None, parse_docstring=False, error_boundary=True, args_schema=None, description=None)` | Compose `tool(name, ...)` with the recoverable-error boundary and, optionally, `with_output_schema`. | The standard way to build a policy-package, MCP, or executor tool; `error_boundary=False` opts a tool that already returns failures as data out of the boundary; `args_schema`/`description` serve tools whose schema is not inferable from a signature (MCP). |
| `with_output_schema(model)` | Append a Pydantic output model's JSON schema to a tool's description and validate/normalize every non-string result against it. | Lets a tool advertise structured output even though no provider tool-call protocol carries one; raises `ToolNonRecoverableException` on a drifted return value. |
| `enable_recoverable_arguments(tools)` | Set `handle_validation_error` on each tool so malformed call arguments return an `ERROR: ...` result instead of raising out of `agent.invoke()`. | Mutates and returns the given list; called on the fully assembled tool list just before handing it to an agent builder, in both `NodeExecutor.run_attempt()` and `Hook.invoke_agent()`. |
| `load_local_tools(references)` (`local_tool`) | Import `<path>:<symbol>` overlay `local_tools` references as `BaseTool` instances, executing each source file once. | `node_executor.load_node_tools()` loads each node's configured local tools from the audited source snapshot; `validate_tool_sources` loads every referenced symbol in one batch. |
| `load_mcp_tools(references, servers)` (`mcp_tool`) | Resolve `<server>:<tool>` through `servers` (name to streamable-HTTP URL, from `settings.load_mcp_servers()` over `config/mcp.toml`), connect, find the tool, and wrap it as a `BaseTool` built with `robust_tool` and `with_output_schema`; each server's tools are listed once. | `node_executor.load_node_tools()` loads each node's `mcp_tools`; every call opens a fresh session, and a server-side error comes back as an `ERROR: ...` result. |

## `src/executor/request.py`

This module defines `RequestDocument` and `RunRequest`. A request document contains a logical name, media type, and either uploaded bytes or a caller path. A run request contains text, documents, and an explicit `copy_user_docs` flag (default `False`). `copy_user_docs` is fully independent from the workspace `copy_graph_files` setting: `copy_graph_files` controls whether policy-package artifacts (resources, audit sources, agent prompt) are copied into the workspace, while `copy_user_docs` controls whether uploaded request-document bytes are copied into `request/files/`. `ExecutionWorkspace.initialize()` creates the `request/` copy area whenever either flag is `True`, so `copy_user_docs=True` works even with `copy_graph_files=False`. The module validates safe unique names, existing non-symlink paths, and non-empty requests, raising `executor.tool.ToolNonRecoverableException` on failure. Plain `list_request_documents()` and `read_request_document()` functions support ordinary Python callers; the reader returns complete bytes. `request_document_tools()` builds its tools with `executor.tool.robust_tool()`, so a lookup or bounds failure (`ToolRecoverableException`) comes back to the model as an `ERROR: ...` result through the shared boundary instead of a module-local decorator.

## `src/executor/history.py`

This module owns validated in-memory history and crash-resistant finalized writes.

### Classes

| Class | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `HistorySession` | Hold one execution's history document, validate it against schema and graph, provide isolated reads, and append atomically. | Path, execution ID, `PolicyGraph`, in-memory document, optional schema path | Slotted dataclass with an executor-owned mutable document | Scheduling persistence and the trusted source for resume reconstruction. |

### `HistorySession` operations

| Operation | Input | Output or side effect | Why and where needed |
| --- | --- | --- | --- |
| `initialize()` | New path, execution ID, graph, optional schema and timestamp | Writes and returns empty graph-bound history | Workspace initialization. |
| `load()` | Existing path, execution ID, graph, optional schema | Validated `HistorySession` | Workspace loading and safe resume. |
| `document` | None | Deep copy of complete document | CLI `inspect` and callers. |
| `entries` | None | Tuple of deep-copied entries | Coordinator new-run check and replay. |
| `hook_entries` | None | Tuple of deep-copied hook attempts | Hook resume and inspection. |
| `find_entry(node_id=None, attempt=None, status=None, *, fields=None, hook_phase=None)` | Optional node and attempt filters, field names, and hook phase | Copy of the latest match or its selected fields, or `None` | `HookExecutor` reads the last status and attempt for a hook slot to decide whether to skip or retry. |
| `append(entry)` | Proposed node entry | Validates and flushes one line to the staging file | Records each completed attempt. |
| `append_hook(entry)` | Proposed hook entry | Validates and flushes one line to the same file | Records lifecycle-hook attempts. |
| `finalize()` | Staged history | Publishes the final JSON and removes the staging file | Exports the execution summary and all attempts. |

### Helper

| Helper | Input | Output or side effect | Purpose |
| --- | --- | --- | --- |
| `_atomic_write_json()` | Destination path and document | Temporary-file write, flush, `fsync`, then `os.replace` | Prevents partially written finalized history and cleans temporary files on failure. |

## `src/executor/hook.py`

| API | Responsibility |
| --- | --- |
| `Hook` | Shared abstract base for a deterministic or optionally agent-backed hook attempt. |
| `GraphHook` | Author base for `pre_run` and `post_run` hooks. |
| `NodeHook` | Author base for `pre_node` and `post_node` hooks; adds `node_id`, `node_attempt`, and `node_result`. |
| `HookResult` | Validated hook summary and optional executor-applied memory replacement. `structured_result` is always null here; `build_hook_result_model()` types it for a `no_llm` `pre_node` hook of a node with an `output_schema`. |
| `HookResultWithDecision` | Decision-carrying hook result, which extends `HookResult`. `build_hook_result_model()` narrows its `decision` to the branch names of a `no_llm` decide node. |

`Hook.invoke_agent()` accepts an instruction plus selected resource paths, optional request-document tools, ordinary tools, and skill names. Resource selections are trusted hook configuration and are not deduplicated; the helper enforces path safety, existence, count, and total-byte limits. Skill names are looked up in the workspace registry, and repeated skill names are mounted once. The assembled tool list passes through `executor.tool.enable_recoverable_arguments()` before reaching the Deep Agent, so a malformed tool call returns an `ERROR: ...` result instead of failing the hook attempt.

## `src/executor/hook_executor.py`

| API | Responsibility |
| --- | --- |
| `HookExecutor` | Own all four configured hook phases, model resources, loading, attempts, result application, hook-history persistence, and the currently running hook for one workspace. Accepts optional `track_usage` and `track_trajectory` booleans (both default `True`) to control which fields are included in hook history entries. |
| `load_hook_class()` | Load one audited concrete hook subclass (from `executor.hook`) from a `<path>:<class>` reference, checking it against the expected base. |
| `apply_hook_result()` | Atomically apply an optional hook-requested memory replacement. |

`HookExecutor.pre_run()`, `post_run()`, `pre_node(node_id)`, and `post_node(node_id, node_attempt, node_result)` call the shared `_run()` implementation with the corresponding phase and optional node identity. `_run()` skips an absent or previously completed hook slot, assigns the next attempt number, loads the audited class against the expected base, applies the validated result, and appends one schema-validated hook-history entry. A hook slot is keyed by `(phase, node_id)`. The validation model comes from `build_hook_result_model()`: a `HookResult` whose `structured_result` must be null. For a `pre_node` hook of a `no_llm` node it also adds a `decision` limited to a `no_llm` decide node's branch names and types `structured_result` by the node's `output_schema`. A `decision` on any other hook, or a non-null `structured_result` without an `output_schema`, fails the attempt. Failures are persisted before being raised as `HookError`. `current_hook_id` exposes the running hook (`pre_run`, `post_run`, or `<phase>.<node_id>`) for live visualization and is cleared on both success and failure.

## `src/executor/node.py`

This module defines the resolved execution input and bounded semantic output for a node attempt.

### Classes and types

| Type | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `NodeExecutionSpec` | Resolve one graph node plus additive guidance, references, and skill names. | Workspace `InitVar` and node ID | Frozen slotted dataclass with copied node and tuple-backed references and skill names | Clean handoff from deterministic coordinator to agent layer. |
| `NodeExecutionSpecError` | Report unknown nodes or unavailable selected skills. | Message | `ValueError` subtype | Coordinator maps preparation failure to `missing_input`. |
| `NodeResult` | Parse and bound the agent's semantic response. | Summary, optional decision, evidence refs, reason codes | Pydantic model with forbidden extras and unique lists | Deep Agent response format, runtime validation, history result. |
| `SummaryText` | Annotated string contract | String | Stripped 1–10,000 character value | Bounds result summaries. |
| `DecisionText` | Annotated identifier contract | String | Stripped lowercase identifier up to 128 characters | Safe decide outcomes. |
| `ReferenceText` | Annotated string contract | String | Stripped value up to 2,048 characters | Bounded evidence locators. |
| `ReasonCodeText` | Annotated identifier contract | String | Stripped lowercase identifier up to 128 characters | Machine-readable result reasons. |

`NodeResult.require_unique_lists()` runs after field validation and rejects duplicate evidence references or reason codes.

## `src/executor/prompt/prompt.py`

This module performs deterministic current-node prompt assembly and defines no classes.

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `assemble_node_instruction()` | Node ID, attempt at least 1, node mapping, optional graph and node guidance | Markdown instruction ending in a newline | Gives each fresh agent only node-varying instructions while the stable behavior contract remains in `prompt/executor.md`. |

For decide nodes, the function adds outcome names and descriptions. It does not include successor node IDs, preventing the model from taking over routing.

## `src/executor/runtime.py`

### create_coordinator

`create_coordinator` is a plain public function shared by the CLI and evaluator. It supplies the caller's checkpointer to both node and hook executors, passes the session to the coordinator and hook executor, and returns their `ExecutionCoordinator`. It does not open/close checkpoint resources or sessions, create/delete workspaces, load provider configuration, or suppress exceptions. Callers use LangGraph's checkpoint context manager for cleanup, including construction and execution failures.

```python
from langgraph.checkpoint.sqlite import SqliteSaver
from executor.runtime import create_coordinator

with SqliteSaver.from_conn_string(str(workspace.raw_checkpoints_path)) as checkpointer:
    coordinator = create_coordinator(workspace=workspace, checkpointer=checkpointer, provider_session=session, additional_tools=tools)
    status = coordinator.run()
```

Use `resume()` instead of `run()` for an existing execution, or call `step()` as appropriate while the supplied checkpointer remains available. With SQLite, checkpoint data remains on disk after the context exits and can be reopened later. Other callers may supply a different `BaseCheckpointSaver`, including an in-memory saver.

| Parameter | Type / default | Meaning |
| --- | --- | --- |
| `workspace` | `ExecutionWorkspace`, required | Already initialized or loaded workspace. |
| `checkpointer` | `BaseCheckpointSaver[Any]`, required | Open caller-owned saver, shared by node and hook executors. |
| `provider_session` | `ProviderSession`, required | Borrowed open session. The coordinator resolves each node attempt's handle and hooks resolve theirs lazily. |
| `additional_tools` | `Sequence[BaseTool] = ()` | Extra node tools, supplied as native LangChain tools; no evaluator dependency. |
| `tracking` | `TrackingSettings \| None = None` | Defaults to fresh tracking settings; shared with coordinator and hook flags. |

All arguments are keyword-only. The coordinator resolves `ModelSelection(node.model_profile or "executor")` per attempt and passes the `ModelHandle` to `NodeExecutor.run_attempt(..., handle=...)`; `no_llm` nodes get `handle=None`. `run_attempt` derives the harness profile key from the handle's model with `harness_profile_key`, so nodes can mix providers. The former CLI `build_checkpointer` helper is replaced by direct use of LangGraph's checkpoint context manager.


This module is the deterministic scheduler and control-policy engine.

### Classes and types

| Type | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `ExecutionStatus` | Closed status vocabulary for node attempts, hook attempts, and runs, defined in `executor.types`. | N/A | `StrEnum` with `completed`, `failed`, `blocked`, or `needs_review`; members equal their string values. | Shared return type, history status, and CLI status. |
| `ErrorCode` | Closed machine-readable failure codes, defined in `executor.types`. | N/A | `StrEnum` with `broken_workspace`, `missing_input`, `invalid_output`, `invocation_error`, `provider_failure`, `interrupted`, or `hook_error`. | Recorded in `errors[].code` for node and hook attempts. |
| `ExecutionRuntimeError` | Report unsafe run/resume state or impossible routing state. | Message | `RuntimeError` subtype | Prevents silent continuation from inconsistent history. |
| `ExecutionCoordinator` | Own current position, attempts, status, run/resume loop, routing, and graph-node history finalization. | Keyword-only `ExecutionWorkspace`, `NodeExecutor`, `HookExecutor`, and optional `TrackingSettings` | Stateful coordinator returning `ExecutionStatus` | Central orchestration object used by CLI and Python API. |

### `ExecutionCoordinator` operations

| Operation | Input | Output or state transition | Why and where needed |
| --- | --- | --- | --- |
| Constructor | Workspace, configured node executor, configured hook executor, and optional tracking settings | Validates that all use the same workspace and initializes scheduling state; defaults to all tracking enabled | Keeps model, tools, loading, and checkpoint details outside graph coordination. |
| `run()` | Empty finalized history | Final status after synchronous loop | Starts a new execution at the first entry node. |
| `resume()` | Loaded finalized history and raw checkpoint database | Reconstructed or eventual final status | Safely continues interrupted work. |
| `_continue_execution()` | Current coordinator state | Loops until terminal status | Shared run/resume engine. |
| `_run_current_node()` | Current node and attempt state | Appends success/failure and advances or terminates | Performs preparation, invocation, response parsing, validation, and deterministic routing. |
| `_record_failure()` | Node/attempt/timestamps, `error_code` (`ErrorCode`), `error_message`, `control_name` (`ControlName`, resolved by callers through `FAILURE_CONTROL_FIELDS`), `agent_invoked`, optional `raw_messages` | Appends failure entry with an `errors` array and optionally sets terminal status | Single implementation of retry and terminal control behavior; always records structured error info regardless of tracking settings. |
| `_rebuild_from_history()` | Workspace history | Restored entry index, current node, attempts, and status | Verifies exact scheduling history before resume. |
| `_advance(next_nodes)` | Validated route list | Selects successor or next entry path | Implements single-successor and sequential-entry semantics. |
| `_current_node()` | Current state | Node ID or `ExecutionRuntimeError` | Central non-null assertion. |

### Module functions

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `_deterministic_route()` | Graph node and validated `NodeResult` | Zero- or one-element next-node list | Ensures route comes only from graph and declared outcome. |

The coordinator catches ordinary invocation exceptions but intentionally does not catch `BaseException` values such as `KeyboardInterrupt`.

## Shared model telemetry: `src/provider/telemetry.py`

The executor imports generic model telemetry from `provider.telemetry`;
its former `telemetry/provenance.py` module has been removed.
`ModelUsageRecorder` is the single LangChain callback for aggregate
provider-normalized usage and caller timing. Model attribution lives on
`ModelHandle.metadata` (`provider.contracts.ModelMetadata`). The recorder keeps
its values in memory and does not interpret provider payloads or write files.

| API | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `ModelUsageRecorder` | Model callback events | Thread-safe in-memory usage snapshot | Sums tokens, cache activity, provider-reported latency, and client-measured per-call wall-clock latency across model calls. |

Implementation notes:

- Session-resolved handles attach their recorder to the model automatically. Nodes, hooks, baseline, and LLM-routing read `handle.metadata` for attribution and `handle.telemetry` for usage, without retaining a second handle field or registering the recorder again. Shared conversations read handle snapshots. Raw node/hook/baseline/routing models retain invocation-level callback registration.
- `ProviderSession.usage` sums the usage of every handle in the session; executor history and trajectories remain separate.
- `on_llm_start` records a `time.monotonic()` start time keyed by the call's `run_id`, since one attempt can have overlapping or interleaved model calls; a single shared "last start time" would be overwritten by a second call starting before the first ends.
- `on_llm_end` reads `response_metadata["model_usage"]`; `on_llm_error` reads the same typed record from `ProviderError.usage`. Both use one `_finish` path for aggregation and caller timing. The recorder does not convert or validate provider metrics.
- Each started call is completed only once, so duplicate terminal callbacks do not double-count usage.
- All accumulation happens under a `threading.Lock`, since callbacks can fire from different threads.
- `snapshot()` returns `None` only until the first call finishes. Completed calls without usage still contribute caller timing; unreported numeric aggregate categories remain zero.
- Finalized history owns persistence. Checkpoint-based resume does not recover the recorder's in-memory aggregate usage after process interruption.

## `src/executor/telemetry/trajectory.py`

This module builds the structured `trajectory` field and the raw audit backup from a node or hook attempt's flat LangChain message list.

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `serialize_messages()` | LangChain message objects or plain dicts | JSON-safe dicts | Prefers `model_dump()`, passes plain dicts through, and falls back to a minimal `{"type", "content"}` shape so serialization never raises. |
| `write_trajectory()` | Audit directory, owner ID (node or hook ID), attempt, messages | Raw backup file at `audit/trajectories/<owner_id>-<attempt>.json` | Independent audit copy, written regardless of the `tracking.trajectory` setting. |
| `build_trajectory()` | Flat message list | Structured `Trajectory` with turns, tool invocations, and per-turn usage, or `None` if no AI messages exist | Inlined into the finalized history entry when `tracking.trajectory` is enabled. |
| `build_execution_summary()` | All node and hook history entries | `execution_graph_summary` aggregate (node/hook counts, tool usage, total usage, elapsed time, status counts) | Computed once at finalize time from already-recorded entries. |

Implementation notes:

- A turn is one LLM request/response cycle: the non-AI message that triggered the call, the AI response (without `tool_calls`, redundant with `tool_invocations`), and the tool messages produced before the next AI message. Tool invocations are paired to their AI message by matching `tool_call_id`.
- Per-turn usage reads the same provider-owned `model_usage` record as the callback. It does not interpret native metrics or fall back to older raw `usage_metadata`.
- Inline base64 images in tool results are summarized as `[image:media_type]` strings to avoid bloating history.
- Called from `ExecutionCoordinator._run_current_node()` in `runtime.py` for node attempts, and from `HookExecutor._record_invocation()` in `hook_executor.py` for hook attempts (reading `hook.raw_messages`, populated by `Hook.invoke_agent()` in `hook.py`).
- Sub-agents are disabled in the current agent configuration, so one attempt currently produces exactly one trajectory; nested agent conversations are not yet modeled.

## `src/executor/utils.py`

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `json_schema_to_pydantic_type()` | JSON Schema object and generated model name | Pydantic-compatible Python type | Shared conversion for schema-typed structured data, including objects, arrays, nullable unions, scalar types, and local references. |
| `format_hook_id()` | Hook phase and optional node ID | Stable hook identifier | Names graph- and node-level hook slots consistently. |
| `atomic_write_text()` | Path and text | Atomically replaced file | Persists executor state without partial writes. |

## `src/executor/validation.py`

This module combines JSON Schema validation with domain-aware checks.

### Classes

| Class | Responsibility | Important fields or behavior | Where needed |
| --- | --- | --- | --- |
| `ValidationIssue` | Stable, sortable diagnostic record. | `code`, JSON-style `path`, `message`, optional scalar `invalid_value` | All schema and graph validation errors. |
| `ValidationError` | Base aggregate exception. | Sorts issues and renders `code at path: message` lines | JSON loading and shared caller handling. |
| `GraphValidationError` | Graph-specific schema/domain error. | `ValidationError` subtype | `PolicyGraph.load()`. |
| `OverlayValidationError` | Overlay schema/target error. | `ValidationError` subtype | `PolicyGraph.load()`. |
| `HistoryValidationError` | History schema/identity error. | `ValidationError` subtype | `HistorySession`. |
| `HistoryGraphValidationError` | History-to-graph semantic conflict. | `ValueError` subtype | `HistorySession.load()`. |
| `NodeResultCategoryError` | Result violates observe/process/decide rules. | `ValueError` subtype | Coordinator response validation. |
| `Route` | Internal edge record for graph validation. | Frozen `source`, `target`, JSON path | Topology and reference diagnostics. |

### Public functions

| Function | Input | Output or error | Why and where needed |
| --- | --- | --- | --- |
| `load_json_object()` | Path | Dictionary or `ValidationError` | Consistent UTF-8 JSON object loading for graph, overlay, and history. |
| `validate_relative_path()` | Path text | Normalized `PurePosixPath` or `ValueError` | Shared traversal and normalization check for bounded resource and request-document readers. |
| `validate_resources_directory()` | Optional package-layout path | Resolved directory, `None`, or `ValueError` | Rejects non-directory, symbolic-link, and unsupported graph-resource entries before package loading. |
| `validate_graph()` | Graph dictionary and optional schema path | `None` or `GraphValidationError` | Enforces structural, reference, routing, segment, reachability, and acyclicity contracts. |
| `validate_overlay()` | Overlay dictionary, graph dictionary, optional schema path | `None` or `OverlayValidationError` | Binds additive data to exact graph ID/hash and known nodes. |
| `validate_history()` | History, execution ID, optional graph identity and schema | `None` or `HistoryValidationError` | Enforces document structure and execution/graph identity. |
| `validate_history_graph()` | History and graph-like object | `None` or `HistoryGraphValidationError` | Enforces known nodes, categories, attempts, outcomes, and successful routes. |
| `validate_node_result()` | `NodeResult` and node mapping | Same result or `NodeResultCategoryError` | Enforces category-specific semantic result rules. |
| `canonical_graph_hash()` | Graph dictionary | `sha256:<hex>` | Overlay targeting, history binding, and package identity. |

### Validation helpers

| Helper group | Functions | Responsibility |
| --- | --- | --- |
| JSON Schema | `_load_schema`, `_schema_issues`, `_safe_invalid_value` | Cache schema objects and normalize validator errors into stable issues without embedding complex invalid data. |
| Graph orchestration | `_graph_issues`, `_iter_routes` | Collect edges and all domain issues in stable order. |
| References and routing | `_entry_issues`, `_route_issues`, `_policy_reference_issues` | Check roots, route targets, single successors, and declared policy sources while allowing intra-entry OR-merges. |
| Segments | `_segment_issues` | Check unique segment IDs, known nodes, and exactly-one node assignment when segments exist. |
| Topology | `_topology_issues`, `_reachable_nodes`, `_cycle_nodes` | Check complete reachability, disjoint entry paths, and DAG status using deterministic traversal and topological reduction. |

## `src/executor/agent/__init__.py`

Marks `agent` as the package of interchangeable `executor_type` implementations
(`deepagent`, `reactagent`, `no_llm`); defines no exports of its own. Import
`NodeExecutor`, `AgentConfigurationError`, and `ExecutorType` directly from
`executor.node_executor`.

## `src/executor/node_executor.py`

This module owns the generic node-agent execution boundary shared across
all `executor_type` values; it dispatches to a `build_*` function from the
matching `*_executor` package to construct the actual compiled agent.

### Module-level exports

| Export | Responsibility | Why and where needed |
| --- | --- | --- |
| `ExecutorType` | `StrEnum` of the three switch values, defined in `executor.types`: `no_llm`, `deepagent`, `reactagent`. | Typed contract for `NodeExecutionSpec.agent_type`, `NodeExecutor.default_executor_agent_type`, and per-node graph configuration. |
| `DEFAULT_EXECUTOR_TYPE` | Default switch value (`"deepagent"`), matching prior unconditional behavior. | Keeps existing callers working without passing `executor_type`. |
| `AgentConfigurationError` | Report invalid model, profile, or executor-type configuration. | `ValueError` subtype raised before unsafe or ambiguous agent construction; shared by all executor types. |
| `AGENT_BUILDERS` | Maps each `ExecutorType` to its `build_*` function. | Single source of truth `NodeExecutor` consults to select agent construction. |
| `load_node_tools()` | Loads the `BaseTool` objects referenced by one node's overlay `local_tools` list, plus its `mcp_tools` list via `load_mcp_tools()`, from the audited source snapshot. | Called once per attempt in `run_attempt()` so each node agent gets only its configured tools. |

### Classes

| Class | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `NodeExecutor` | Reuse stable workspace/checkpoint resources while creating a fresh bounded agent per graph-node attempt, dispatching on `executor_type`. | Workspace, checkpointer, and `executor_type` (`"no_llm"`, `"deepagent"`, or `"reactagent"`); a `ModelHandle` per attempt | Current handle, SQLite saver, prompt, per-`executor_type` builder scratch state (`builder_state`) | Graph-node execution boundary called by coordinator. |

### `NodeExecutor` operations

| Operation | Input | Output or side effect | Why and where needed |
| --- | --- | --- | --- |
| Constructor | Workspace, checkpointer, tools, default `executor_type` | Validates configuration, reads prompt, selects the `build_*` function per node's `executor_type` | Establishes stable node resources once per coordinator; holds no model or session. |
| `run_attempt()` | `NodeExecutionSpec`, attempt number, `ModelHandle` (None only for `no_llm`), input messages | Raw agent invocation result | Runs the handle's model for the whole attempt, builds current system prompt and tools (request-document tools, `node.local_tool_references` and `node.mcp_tool_references` loaded via `load_node_tools()`, and `additional_tool_list`), wraps the combined list with `executor.tool.enable_recoverable_arguments()`, then delegates agent construction to the selected `build_*` function. A model-backed type with `handle=None` raises `AgentConfigurationError`. |
| `current_handle` | None | Handle of the current or latest attempt, cleared before each resolution | Source of `current_agent_record` (the handle's `ModelMetadata`, dumped without `None` values) and `current_usage`. |
| `current_usage` | None | Current or latest attempt usage, or null before a model response or for `no_llm` | Supports live monitoring and finalized history without a second usage store. |
| `has_attempt_checkpoint()` | Node ID and attempt | Boolean | Resume detects invocation state not represented in finalized history. |

### Agent construction inputs and outputs

| Aspect | Current value |
| --- | --- |
| Model | Coordinator-constructed `ChatBedrockConverse` using `[agents.executor].model_id` |
| Stable prompt | Workspace `.agents/executor.md` |
| Variable prompt | Result of `assemble_node_instruction()` |
| Tools | Empty list |
| Subagents | Empty list; general-purpose subagent disabled in harness profile |
| Excluded harness tool | `execute` |
| Memory source | Workspace `/memory.json`, rendered to `/memory.md` |
| Backend | Workspace filesystem, optionally composed with only selected skills |
| Response format | `NodeResult` |
| Checkpointer | SQLite at `audit/langgraph-checkpoints.sqlite` |
| Invocation thread | `<execution_id>:<node_id>:<attempt>` |

## `src/executor/agent/deepagent/builder.py`

Builds the isolated Deep Agent runtime for the `"deepagent"` `executor_type`.

| Export | Responsibility | Input | Output | Why and where needed |
| --- | --- | --- | --- | --- |
| `build_deepagent()` | Registers the harness profile (idempotent per key via `register_harness_profile()`), lazily creates workspace-backed resources in `executor.builder_state`, then builds one Deep Agent. | `NodeExecutor`, `NodeExecutionSpec`, tools, system prompt | Compiled Deep Agent | The `"deepagent"` entry in `node_executor.AGENT_BUILDERS`. |
| `_resources_for()` | Effective node specification | Backend, permissions, optional skills search roots | Caches per-node skill mounts while using current workspace files at access time. |

## `src/executor/agent/deepagent/harness.py`

Owns Deep Agents integration shared by node and hook agents:
`harness_profile_key()` reads the model's LangChain provider identity,
`EXECUTOR_HARNESS` defines the shared tool/subagent settings, and
`register_harness_profile()` is the single registration guard: it ignores repeats of the same profile and rejects conflicting registrations for the same key.
These helpers are not exported by provider.

## `src/executor/agent/deepagent/skills_index.py`

| Class | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `SkillsIndex` | Minimal backend that lists only selected skill directory names. | Sequence of names | `BackendProtocol` implementation with root-only `ls()` | Prevents node and hook agents from enumerating unselected skills. |

## `src/executor/agent/reactagent/builder.py`

| Export | Responsibility | Why and where needed |
| --- | --- | --- |
| `build_reactagent()` | Minimal `langchain.agents.create_agent` placeholder forwarding only model, tools, system prompt, and supplied middleware. Result handling, ToolControl, checkpointer, memory, and workspace/skill permissions remain TODO (unlike `build_deepagent`). | The `"reactagent"` entry in `node_executor.AGENT_BUILDERS`. |

## `src/executor/agent/deepagent/permissions.py`

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `filesystem_permissions()` | Workspace, optional selected skill names | Ordered list of `FilesystemPermission` rules | Shared fail-closed filesystem boundary for node and hook agents. |

## `src/executor/prompt/executor.md`

This is a packaged runtime asset rather than a Python script. Workspace initialization copies it to `.agents/executor.md`, and `NodeExecutor` uses that copy as the stable first part of every node system prompt.

| Instruction area | Responsibility | Why needed |
| --- | --- | --- |
| Source authority | Use supplied graph instructions and additive guidance without reconstructing requirements externally. | Preserves graph as the executable contract. |
| Tool use | Reserve todo/planning tools for multi-part findings and submit immediately when the plan is complete. | Avoids unnecessary agent turns and repeated work. |
| Evidence | Cite concrete locations, preserve uncertainty, never invent missing evidence. | Supports auditable semantic results. |
| Working memory | Read definitions/scopes, update matching variables, avoid copying history into memory. | Keeps cross-node state useful and bounded. |
| Workspace boundaries | Prefer injected memory, then read relevant supplied documents or resources through bounded tools; use only selected skills and no general filesystem operations. | Keeps input access ordered, bounded, and consistent with the runtime interface. |
| Response | Return only structured result and use a standard missing-input signal. | Enables reliable parsing and control classification. |
