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
| `build_parser()` | None | Configured parser with validation, execution, AWS, and Codex subcommands | Central command definition used by `main()`. |
| `main(argv=None)` | Optional argument sequence; defaults to process arguments | Integer exit code; prints expected `OSError`, `RuntimeError`, or `ValueError` failures to stderr | Stable CLI boundary and testable entry point. |
| `_validate(arguments)` | `policy_package` path | Loads package and prints graph/package identity plus `status: valid` | Offline package validation. |
| `_run(arguments)` | Workspace and policy-package arguments | Runs coordinator and prints final execution status as JSON | Starts a workspace that has empty finalized history. |
| `_resume(arguments)` | Same inputs as `_run` | Resumes coordinator and prints reconstructed/final status | Continues an existing workspace. |
| `_inspect(arguments)` | Same workspace-loading inputs | Prints the validated finalized history document | Readable execution inspection without exposing raw checkpoints. |
| `_codex_check(arguments)` | No command-specific values | Prints app-server authentication state without a model turn | Offline account diagnostics. |
| `_codex_login(arguments)` | No command-specific values | Starts ChatGPT device login and waits for completion | Establishes subscription-backed app-server authentication. |
| `_load_workspace(arguments)` | Parsed workspace and package | `ExecutionWorkspace` | Shared load path for run/resume/inspect. The execution ID is inferred from the workspace directory name. |
| `_coordinator(workspace, checkpointer)` | Loaded workspace and open SQLite saver | `ExecutionCoordinator` | Loads model IDs, tracking, AWS client/models, and delegates assembly to `create_coordinator`. |
| `_print_status(command, workspace, status)` | Command name, workspace, execution status | JSON to stdout | Stable machine-readable run/resume response. |
| `_print_json(document)` | Mapping | Sorted, indented UTF-8 JSON to stdout | Common deterministic presentation. |

The CLI `init` command and Python callers create workspaces through `ExecutionWorkspace.initialize()` before `run`.

`run` and `resume` accept `--record-model-calls`. The flag affects only model calls made by that command and appends minimal successful-call records to the workspace `model-calls.jsonl`. Without the flag, detailed records are neither collected nor written.

## `src/codex_provider/model.py`

`CodexAppServerChatModel` adapts the official Codex Python SDK to LangChain's `BaseChatModel` boundary. It lazily starts one app-server process, creates an isolated ephemeral thread for each model call, requests JSON-Schema-constrained output, and converts returned tool-call descriptions into `AIMessage` tool calls for the existing Deep Agents loop. `close()` stops the reusable app-server process. `CodexProviderError` reports authentication and response-contract failures.

## `src/executor/settings.py`

`load_agent_model_settings()` validates `config/agents.toml` into one global provider selection and per-agent `AgentModelSettings` values. Each agent can define `aws`, `codex`, and `openrouter` model entries. Codex agents require an explicit reasoning level; OpenRouter reasoning is optional because support varies by model.

## `src/openrouter_provider/model.py`

`create_openrouter_model()` loads the ignored repository `.env` file without overriding the process environment, requires `OPENROUTER_API_KEY`, and constructs the dedicated LangChain `ChatOpenRouter` integration with the configured model and optional reasoning effort.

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
| `hook_classes`, `hook_source_path(node_id)` | Optional overlay hooks | Copied class-reference mapping and validated package path | Workspace snapshots and lifecycle loading. |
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
| `_materialize_request()` | Typed request and request directory | Sanitized metadata plus in-process documents or retained copies | Enforces the required `retain_documents` choice. |
| `_initialize_skills()` | Canonical package `skills/` directory | Name-to-directory mapping | Validates each skill once and constructs the workspace registry. |

Important outputs of `initialize()` include an empty graph-bound history and `.complete` written last. On failure, the exact incomplete directory is retained for inspection.

## `src/executor/request.py`

This module defines `RequestDocument` and `RunRequest`. A request document contains a logical name, media type, and either uploaded bytes or a caller path. A run request contains text, documents, and the required `retain_documents` boolean. The module validates safe unique names, existing non-symlink paths, explicit retention, and non-empty requests. Plain `list_request_documents()` and `read_request_document()` functions support ordinary Python callers; the reader returns complete bytes. `request_document_tools()` provides equivalent agent tools that read complete files by default, retain optional bounded text chunking, and format supported media.

## `src/executor/history.py`

This module owns validated in-memory history and crash-resistant finalized writes.

### Classes

| Class | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `HistorySession` | Hold one execution's history document, validate it against schema and graph, provide isolated reads, and append atomically. | Path, execution ID, `PolicyGraph`, in-memory document, optional schema path | Slotted dataclass with an executor-owned mutable document | Scheduling persistence and the trusted source for resume reconstruction. |

### `HistorySession` operations

History creation reads the format version from `HistoryMetadata.properties.schema_version.const` in the selected history schema. Loading validates the saved version without rewriting it; incompatible histories are rejected and their files stay untouched. Missing optional `hook_entries` are defaulted to an empty list after validation.

New workspaces retain `metadata.json` beside history. The executor's `Metadata` model validates its format when written and loaded. It records bundled graph and overlay schema identifiers, the history schema identifier and version, and artifact versions read from the workspace's audit copies. Overlay node output schema identifiers are included when present. Unversioned formats are null; absent overlay keys are omitted. Graph and overlay schema identifiers describe the bundled contracts, not custom schemas passed to `PolicyGraph.load()`. Loading preserves metadata and still accepts older workspaces without it. Metadata tracks schema and artifact versions; it does not identify the executor's Git revision or guarantee execution compatibility.

| Operation | Input | Output or side effect | Why and where needed |
| --- | --- | --- | --- |
| `initialize()` | New path, execution ID, graph, optional schema and timestamp | Writes and returns empty graph-bound history | Workspace initialization. |
| `load()` | Existing path, execution ID, graph, optional schema | Validated `HistorySession` | Workspace loading and safe resume. |
| `document` | None | Deep copy of complete document | CLI `inspect` and callers. |
| `entries` | None | Tuple of deep-copied entries | Coordinator new-run check and replay. |
| `hook_entries` | None | Tuple of deep-copied lifecycle-hook attempts | Hook resume and inspection. |
| `find_entry(node_id, attempt)` | Node ID and attempt number | Deep copy of matching entry or `None` | Indexed lookup utility for finalized attempts. |
| `append(entry)` | Proposed entry dictionary | Validates and atomically replaces file; rolls back in-memory append on failure | Finalizes every success and failure. |
| `append_hook(entry)` | Proposed hook entry dictionary | Validates and atomically replaces the same history file | Finalizes lifecycle-hook attempts. |

## `src/executor/utils.py`

This module owns shared atomic file-writing helpers.

| Helper | Input | Output or side effect | Purpose |
| --- | --- | --- | --- |
| `atomic_write_json()` | Destination path and document | Temporary-file write, flush, `fsync`, then `os.replace` | Prevents partially written finalized history and cleans temporary files on failure. |
| `atomic_append_jsonl()` | Destination path and records | Reads existing JSONL and atomically replaces it with the appended content | Prevents partially written model-call diagnostics. |

## `src/executor/hooks.py`

| API | Responsibility |
| --- | --- |
| `Hook` | Abstract base for a deterministic or optionally agent-backed lifecycle attempt. |
| `HookExecutor` | Own both configured hook phases, model resources, loading, attempts, result application, hook-history persistence, and the current lifecycle phase for one workspace. |
| `HookResult` | Validated hook summary and optional executor-applied memory replacement. |
| `load_hook_class()` | Load one audited concrete hook subclass from a `<path>:<class>` reference. |
| `apply_hook_result()` | Atomically apply an optional hook-requested memory replacement. |

`Hook.invoke_agent()` accepts an instruction plus selected resource paths, optional request-document tools, ordinary tools, and skill names. Resource selections are trusted hook configuration and are not deduplicated; the helper enforces path safety, existence, count, and total-byte limits. Skill names are looked up in the workspace registry, and repeated skill names are mounted once.

`HookExecutor.pre_run()` and `post_run()` call the shared `_run()` implementation with the corresponding lifecycle ID. `_run()` skips an absent or previously completed hook, assigns the next attempt number, loads the audited class, applies the validated result, and appends one schema-validated hook-history entry. Failures are persisted before being raised as `HookError`. `current_hook_id` exposes the active lifecycle phase for live visualization and is cleared on both success and failure.

## `src/executor/node.py`

This module defines the resolved execution input and bounded semantic output for a node attempt.

### Classes and types

| Type | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `NodeExecutionSpec` | Resolve one graph node plus additive guidance, references, and skill names. | Workspace `InitVar` and node ID | Frozen slotted dataclass with copied node and tuple-backed references and skill names | Clean handoff from deterministic coordinator to agent layer. |
| `NodeExecutionSpecError` | Report unknown nodes or unavailable selected skills. | Message | `ValueError` subtype | Coordinator maps preparation failure to `missing_input`. |
| `NodeResult` | Parse and bound the agent's semantic response. | Summary, optional outcome, evidence refs, reason codes | Pydantic model with forbidden extras and unique lists | Deep Agent response format, runtime validation, history result. |
| `SummaryText` | Annotated string contract | String | Stripped 1–10,000 character value | Bounds result summaries. |
| `OutcomeText` | Annotated identifier contract | String | Stripped lowercase identifier up to 128 characters | Safe decide outcomes. |
| `ReferenceText` | Annotated string contract | String | Stripped value up to 2,048 characters | Bounded evidence locators. |
| `ReasonCodeText` | Annotated identifier contract | String | Stripped lowercase identifier up to 128 characters | Machine-readable result reasons. |

`NodeResult.require_unique_lists()` runs after field validation and rejects duplicate evidence references or reason codes.

## `src/executor/prompt.py`

This module performs deterministic current-node prompt assembly and defines no classes.

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `assemble_node_instruction()` | Node ID, attempt at least 1, node mapping, optional graph and node guidance | Markdown instruction ending in a newline | Gives each fresh agent only node-varying instructions while the stable behavior contract remains in `guidance/executor.md`. |

For decide nodes, the function adds outcome names and descriptions. It does not include successor node IDs, preventing the model from taking over routing.

## `src/executor/runtime.py`

### create_coordinator

`create_coordinator` is a plain public function shared by the CLI and evaluator. It supplies the caller's checkpointer to both node and hook executors and returns their `ExecutionCoordinator`. It does not open/close checkpoint resources, create/delete workspaces, load provider configuration, close caller-owned models, or suppress exceptions. Callers use LangGraph's checkpoint context manager for cleanup, including construction and execution failures.

```python
from langgraph.checkpoint.sqlite import SqliteSaver
from executor.runtime import create_coordinator

with SqliteSaver.from_conn_string(str(workspace.raw_checkpoints_path)) as checkpointer:
    coordinator = create_coordinator(workspace=workspace, model=model, checkpointer=checkpointer, profile_key="aws", additional_tools=tools)
    status = coordinator.run()
```

Use `resume()` instead of `run()` for an existing execution, or call `step()` as appropriate while the supplied checkpointer remains available. With SQLite, checkpoint data remains on disk after the context exits and can be reopened later. Other callers may supply a different `BaseCheckpointSaver`, including an in-memory saver.

| Parameter | Type / default | Meaning |
| --- | --- | --- |
| `workspace` | `ExecutionWorkspace`, required | Already initialized or loaded workspace. |
| `model` | `BaseChatModel`, required | Caller-owned node model. |
| `checkpointer` | `BaseCheckpointSaver[Any]`, required | Open caller-owned saver, shared by node and hook executors. |
| `model_id` | `str \| None = None` | Optional node model identifier. |
| `hook_model` | `BaseChatModel \| None = None` | Defaults to the node model. |
| `hook_model_id` | `str \| None = None` | Defaults to `model_id`. |
| `profile_key` | `str = "aws"` | Node harness profile key; pass the key matching the supplied model. |
| `hook_profile_key` | `str \| None = None` | Defaults to `profile_key`; allows separate hook profiles. |
| `additional_tools` | `Sequence[BaseTool] = ()` | Extra node tools, supplied as native LangChain tools; no evaluator dependency. |
| `tracking` | `TrackingSettings \| None = None` | Defaults to fresh tracking settings; shared with coordinator and hook flags. |

All arguments are keyword-only. The CLI explicitly preserves its `"amazon_bedrock"` profile and configured hook model ID. The evaluator supplies its resolved profiles and converted benchmark tools. The former CLI `build_checkpointer` helper is replaced by direct use of LangGraph's checkpoint context manager.


This module is the deterministic scheduler and control-policy engine.

### Classes and types

| Type | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `ExecutionStatus` | Closed terminal-status vocabulary. | N/A | Literal `completed`, `failed`, `blocked`, or `needs_review` | Shared return type and CLI status. |
| `ExecutionRuntimeError` | Report unsafe run/resume state or impossible routing state. | Message | `RuntimeError` subtype | Prevents silent continuation from inconsistent history. |
| `ExecutionCoordinator` | Own current position, attempts, status, run/resume loop, routing, and graph-node history finalization. | Keyword-only `ExecutionWorkspace`, `NodeExecutor`, and `HookExecutor` | Stateful coordinator returning `ExecutionStatus` | Central orchestration object used by CLI and Python API. |

### `ExecutionCoordinator` operations

| Operation | Input | Output or state transition | Why and where needed |
| --- | --- | --- | --- |
| Constructor | Workspace, configured node executor, and configured hook executor | Validates that all use the same workspace and initializes scheduling state | Keeps model, tools, loading, and checkpoint details outside graph coordination. |
| `run()` | Empty finalized history | Final status after synchronous loop | Starts a new execution at the first entry node. |
| `resume()` | Loaded finalized history and raw checkpoint database | Reconstructed or eventual final status | Safely continues interrupted work. |
| `_continue_execution()` | Current coordinator state | Loops until terminal status | Shared run/resume engine. |
| `_run_current_node()` | Current node and attempt state | Appends success/failure and advances or terminates | Performs preparation, invocation, response parsing, validation, and deterministic routing. |
| `_record_failure()` | Node/attempt/timestamps, error, control name, invocation flag | Appends failure and optionally sets terminal status | Single implementation of retry and terminal control behavior. |
| `_rebuild_from_history()` | Workspace history | Restored entry index, current node, attempts, and status | Verifies exact scheduling history before resume. |
| `_advance(next_nodes)` | Validated route list | Selects successor or next entry path | Implements single-successor and sequential-entry semantics. |
| `_current_node()` | Current state | Node ID or `ExecutionRuntimeError` | Central non-null assertion. |
| `_agent_record()` | Latest reported identity with configured fallback | Provider/model/reasoning dictionary | History provenance independent of optional call tracing. |

### Module functions

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `_deterministic_route()` | Graph node and validated `NodeResult` | Zero- or one-element next-node list | Ensures route comes only from graph and declared outcome. |
| `_control_for_error()` | History error code | Control field name | Replays failure policy during resume; missing input and invalid output are specialized, all others use `on_error`. |

The coordinator catches ordinary invocation exceptions but intentionally does not catch `BaseException` values such as `KeyboardInterrupt`.

## `src/executor/usage.py`

This module contains the single per-attempt callback used to aggregate LangChain model response metadata.

| API | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `UsageCallback(record_model_calls=False)` | Model responses and tool-start callbacks | Aggregate model usage, per-tool-name counts, and optional minimal model-call records | Tool names come from callbacks with no registry; payloads are not retained. Detailed model-call dictionaries are collected only when requested. |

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
| References and routing | `_entry_issues`, `_route_issues`, `_policy_reference_issues` | Check roots, targets, single successor, no distinct-predecessor fan-in, and declared policy sources. |
| Segments | `_segment_issues` | Check unique segment IDs, known nodes, and exactly-one node assignment when segments exist. |
| Topology | `_topology_issues`, `_reachable_nodes`, `_cycle_nodes` | Check complete reachability and DAG status using deterministic traversal and topological reduction. |

## `src/executor/agent/__init__.py`

This is the agent subpackage facade and defines no classes of its own.

| Export | Source | Why and where needed |
| --- | --- | --- |
| `DeepAgentConfigurationError`, `NodeExecutor` | `agent.deepagent` | Stable imports for bounded agent construction. |

## `src/executor/agent/deepagent.py`

This module builds the isolated model runtime for each node attempt.

### Classes

| Class | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `DeepAgentConfigurationError` | Report invalid model or attempt configuration. | Message | `ValueError` subtype | Fails before unsafe or ambiguous agent construction. |
| `SkillsIndex` | Minimal backend that lists only selected skill directory names. | Sequence of names | `BackendProtocol` implementation with root-only `ls()` | Prevents node and hook agents from enumerating unselected skills. |
| `NodeExecutor` | Reuse stable workspace/checkpoint resources while creating a fresh bounded Deep Agent per graph-node attempt. | Workspace, node model, and harness profile key | Model, SQLite saver, prompt, workspace backend, memory source, per-node resource cache | Graph-node execution boundary called by coordinator. |

### `NodeExecutor` operations

| Operation | Input | Output or side effect | Why and where needed |
| --- | --- | --- | --- |
| Constructor | Workspace, node model, and harness profile key | Registers restrictive harness profile, opens SQLite checkpointer, reads prompt, creates workspace backend | Establishes stable node resources once per coordinator. |
| `run_attempt()` | `NodeExecutionSpec`, attempt number, input messages | Raw Deep Agent invocation result | Builds current system prompt, resources, and structured response contract for one attempt. |
| `current_usage` | None | Current or latest attempt usage, or null before a model response | Supports live monitoring and finalized history without a second usage store. |
| `has_attempt_checkpoint()` | Node ID and attempt | Boolean | Resume detects invocation state not represented in finalized history. |
| `_resources_for()` | Effective node specification | Backend, permissions, optional skills search roots | Caches per-node skill mounts while using current workspace files at access time. |

### Agent construction inputs and outputs

| Aspect | Current value |
| --- | --- |
| Model | Coordinator-constructed `ChatBedrockConverse` using `[agents.executor].model_id` |
| Stable prompt | Workspace `.agents/executor.md` |
| Variable prompt | Result of `assemble_node_instruction()` |
| Tools | Empty list |
| Subagents | Empty list; general-purpose subagent disabled in harness profile |
| Excluded harness tool | `execute` |
| Memory source | Workspace `/memory.md` |
| Backend | Workspace filesystem, optionally composed with only selected skills |
| Response format | `NodeResult` |
| Checkpointer | SQLite at `audit/langgraph-checkpoints.sqlite` |
| Invocation thread | `<execution_id>:<node_id>:<attempt>` |

## `src/executor/agent/permissions.py`

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `filesystem_permissions()` | Workspace, optional selected skill names, and memory-write flag | Ordered list of `FilesystemPermission` rules | Shared fail-closed filesystem boundary for node and hook agents. |

## `src/executor/guidance/executor.md`

This is a packaged runtime asset rather than a Python script. Workspace initialization copies it to `.agents/executor.md`, and `NodeExecutor` uses that copy as the stable first part of every node system prompt.

| Instruction area | Responsibility | Why needed |
| --- | --- | --- |
| Node scope | Execute only the current node, never route or retry autonomously. | Preserves deterministic coordinator ownership. |
| Source authority | Use supplied graph instructions and additive guidance, not the original policy or outside reconstruction. | Preserves graph as the executable contract. |
| Evidence | Cite concrete locations, preserve uncertainty, never invent missing evidence. | Supports auditable semantic results. |
| Working memory | Read definitions/scopes, update matching variables, avoid copying history into memory. | Keeps cross-node state useful and bounded. |
| Workspace boundaries | Read permitted inputs/memory/history, write only memory, avoid audit and executor-owned paths. | Reinforces backend permissions at the prompt layer. |
| Response | Return only structured result and use a standard missing-input signal. | Enables reliable parsing and control classification. |
