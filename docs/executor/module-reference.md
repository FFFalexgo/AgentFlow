# Executor module and script reference

## Reading this reference

Each table describes the current implementation rather than a proposed API. “Output” includes return values, mutations, files, and raised domain errors. Private helpers are included where they carry important behavior.

## `src/executor/__init__.py`

This is the package facade. It contains no classes or executable logic of its own.

| Export group | Exported names | Why and where needed |
| --- | --- | --- |
| Graph and workspace | `PolicyGraph`, `ExecutionWorkspace`, `HistorySession`, `WorkspaceError` | Lets Python callers load packages and create/load execution workspaces without importing implementation modules. |
| Node contracts | `NodeExecutionSpec`, `NodeExecutionSpecError`, `NodeResult`, `assemble_node_instruction` | Supports preparing or validating individual node attempts and testing prompt construction. |
| Runtime | `ExecutionCoordinator`, `ExecutionRuntimeError`, `ExecutionStatus`, `resume_execution` | Main programmatic run/resume interface. |
| Validation | Validation error types, `ValidationIssue`, graph/history/overlay/result validators, `canonical_graph_hash` | Public contract validation and actionable error reporting. |

Input is ordinary Python import resolution. Output is the explicitly bounded `__all__` namespace.

## `src/executor/__main__.py`

This is the `python -m executor` entry point. It contains no classes.

| Operation | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| Import `main` and raise `SystemExit(main())` | Process arguments from `sys.argv` through `cli.main()` | Process exit code 0 or 1 | Makes the package directly executable as a module. |

## `src/executor/cli.py`

The CLI is a thin adapter over `PolicyGraph`, `ExecutionWorkspace`, and `ExecutionCoordinator`.

### Classes

No classes are defined. `argparse.ArgumentParser` and `argparse.Namespace` are used as standard-library types.

### Functions

| Function | Input | Output or side effect | Why and where needed |
| --- | --- | --- | --- |
| `build_parser()` | None | Configured parser with `validate`, `run`, `resume`, and `inspect` subcommands | Central command definition used by `main()`. |
| `main(argv=None)` | Optional argument sequence; defaults to process arguments | Integer exit code; prints expected `OSError`, `RuntimeError`, or `ValueError` failures to stderr | Stable CLI boundary and testable entry point. |
| `_validate(arguments)` | `policy_package` path | Loads package and prints graph/package identity plus `status: valid` | Offline package validation. |
| `_run(arguments)` | Workspace, policy-package, and optional skill-source arguments | Runs coordinator and prints final execution status as JSON | Starts a workspace that has empty finalized history. |
| `_resume(arguments)` | Same inputs as `_run` | Resumes coordinator and prints reconstructed/final status | Continues an existing workspace. |
| `_inspect(arguments)` | Same workspace-loading inputs | Prints the validated finalized history document | Readable execution inspection without exposing raw checkpoints. |
| `_load_workspace(arguments)` | Parsed workspace, package, and skill bindings | `ExecutionWorkspace` | Shared load path for run/resume/inspect. The execution ID is inferred from the workspace directory name. |
| `_parse_skill_sources(values)` | Repeated `REF=PATH` strings | Dictionary mapping exact refs to `Path` values | Converts CLI custom skill roots; rejects malformed and duplicate refs. |
| `_print_status(command, workspace, status)` | Command name, workspace, execution status | JSON to stdout | Stable machine-readable run/resume response. |
| `_print_json(document)` | Mapping | Sorted, indented UTF-8 JSON to stdout | Common deterministic presentation. |

The CLI does not initialize workspaces. A caller must use `ExecutionWorkspace.initialize()` or another repository workflow before `run`.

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
| Source-path properties | None | Package, graph, memory-template, default skills, and optional overlay paths | Workspace initialization and audit snapshot checks. |
| `entry_nodes` | None | Immutable tuple in declared order | Coordinator scheduling. |
| `graph_guidance`, `node_guidance(node_id)` | Optional node ID | Overlay guidance or empty string | Prompt assembly through `NodeExecutionSpec`. |
| `node(node_id)` | Node ID | Deep copy of node dictionary | Coordinator, node specification, graph-aware history validation. |
| `knowledge_refs(node_id)` | Node ID | Merged copied list, graph first | `NodeExecutionSpec`. |
| `skill_bindings(node_id)` | Node ID | Merged copied list, graph first | Skill validation and agent resource mounting. |

### Helper

| Helper | Input | Output | Purpose |
| --- | --- | --- | --- |
| `_merge_references()` | Graph and overlay lists of `{ref: ...}` objects | New list deduplicated by first occurrence of `ref` | Implements additive overlay semantics without mutating either source document. |

## `src/executor/workspace.py`

This module is the aggregate root for durable execution state and skill-source resolution.

### Classes

| Class | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `WorkspaceError` | Domain error for unsafe, incomplete, inconsistent, or unresolvable workspace state. | Error message | `ValueError` subtype | Lets CLI and callers distinguish expected workspace failures. |
| `ExecutionWorkspace` | Create/load one complete workspace and expose canonical paths plus graph/history/skill configuration. | Execution ID, root, `PolicyGraph`, `HistorySession`, optional skill mappings | Slotted mutable dataclass aggregate | Single object passed to coordinator, node specification, and agent boundary. |

### `ExecutionWorkspace` operations

| Operation | Input | Output or side effect | Why and where needed |
| --- | --- | --- | --- |
| Path properties | None | Paths for agents, prompt, audit, checkpoints, memory, history, inputs, skills, and marker | Avoids duplicated path construction across runtime layers. |
| `initialize()` | Execution ID, source input directory, graph, optional store root and skill mappings | Creates workspace, history, audit snapshots, copied inputs, memory, prompt, marker; returns aggregate | One-time preparation of a new isolated execution. |
| `load()` | Workspace root, execution ID, original graph, optional skill mappings | Validated aggregate over existing files | Required before run/resume/inspect. |
| `validate_skill_bindings(bindings)` | Effective binding sequence | No return; raises `WorkspaceError` for missing skill or declared-version mismatch | Fail closed before invoking a node agent. |
| `skill_directory(ref)` | Exact skill ref | Real `<source>/<name>` path | Agent backend construction. |
| `_has_complete_marker(root)` | Workspace root | Boolean | Distinguishes complete from retained incomplete workspaces. |

### Helpers

| Helper | Input | Output or behavior | Purpose |
| --- | --- | --- | --- |
| `_validate_audit_snapshots()` | Workspace root and original graph | No return; rejects missing/different snapshots or unexpected overlay | Prevents loading against altered package inputs. |
| `_validate_execution_id()` | String | No return or `WorkspaceError` | Prevents traversal and ambiguous workspace paths. |
| `_copy_inputs()` | Source and destination directories | Recursive copy; rejects symlinks and non-file/non-directory entries | Creates a bounded, stable input snapshot. |
| `_resolve_skill_directories()` | Ref-to-root mapping | Resolved path mapping | Validates custom source roots and prevents duplicate mounted names. |
| `_skill_identity()` | Skill ref | `(name, version)` | Enforces `skill://<name>@<version>`. |
| `_skill_name()` | Skill ref | Name | Convenience for collision checks. |
| `_skill_version()` | `SKILL.md` path | Declared version or `None` | Reads optional YAML frontmatter safely. |

Important outputs of `initialize()` include an empty graph-bound history and `.complete` written last. On failure, the exact incomplete directory is retained for inspection.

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
| `find_entry(node_id, attempt)` | Node ID and attempt number | Deep copy of matching entry or `None` | Indexed lookup utility for finalized attempts. |
| `append(entry)` | Proposed entry dictionary | Validates and atomically replaces file; rolls back in-memory append on failure | Finalizes every success and failure. |

### Helper

| Helper | Input | Output or side effect | Purpose |
| --- | --- | --- | --- |
| `_atomic_write_json()` | Destination path and document | Temporary-file write, flush, `fsync`, then `os.replace` | Prevents partially written finalized history and cleans temporary files on failure. |

## `src/executor/node.py`

This module defines the resolved execution input and bounded semantic output for a node attempt.

### Classes and types

| Type | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `NodeExecutionSpec` | Resolve one graph node plus additive guidance/references/bindings and validate skills. | Workspace `InitVar` and node ID | Frozen slotted dataclass with copied node and tuple-backed refs/bindings | Clean handoff from deterministic coordinator to agent layer. |
| `NodeExecutionSpecError` | Report unknown nodes or invalid/unavailable skill bindings. | Message | `ValueError` subtype | Coordinator maps preparation failure to `missing_input`. |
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

This module is the deterministic scheduler and control-policy engine.

### Classes and types

| Type | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `ExecutionStatus` | Closed terminal-status vocabulary. | N/A | Literal `completed`, `failed`, `blocked`, or `needs_review` | Shared return type and CLI status. |
| `ExecutionRuntimeError` | Report unsafe run/resume state or impossible routing state. | Message | `RuntimeError` subtype | Prevents silent continuation from inconsistent history. |
| `ExecutionCoordinator` | Own current position, attempts, status, model profile, node executor, run/resume loop, routing, and history finalization. | Keyword-only `ExecutionWorkspace` | Stateful coordinator returning `ExecutionStatus` | Central orchestration object used by CLI and Python API. |

### `ExecutionCoordinator` operations

| Operation | Input | Output or state transition | Why and where needed |
| --- | --- | --- | --- |
| Constructor | Workspace | Loads `executor` model profile, creates `NodeExecutor`, initializes scheduling state | Establishes stable resources for one execution session. |
| `run()` | Empty finalized history | Final status after synchronous loop | Starts a new execution at the first entry node. |
| `resume()` | Loaded finalized history and raw checkpoint database | Reconstructed or eventual final status | Safely continues interrupted work. |
| `_continue_execution()` | Current coordinator state | Loops until terminal status | Shared run/resume engine. |
| `_run_current_node()` | Current node and attempt state | Appends success/failure and advances or terminates | Performs preparation, invocation, response parsing, validation, and deterministic routing. |
| `_record_failure()` | Node/attempt/timestamps, error, control name, invocation flag | Appends failure and optionally sets terminal status | Single implementation of retry and terminal control behavior. |
| `_rebuild_from_history()` | Workspace history | Restored entry index, current node, attempts, and status | Verifies exact scheduling history before resume. |
| `_advance(next_nodes)` | Validated route list | Selects successor or next entry path | Implements single-successor and sequential-entry semantics. |
| `_current_node()` | Current state | Node ID or `ExecutionRuntimeError` | Central non-null assertion. |
| `_agent_record()` | Loaded model profile | Model/reasoning dictionary | History provenance. |

### Module functions

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `resume_execution()` | Policy package root, workspace root, execution ID, optional skill directories | Final `ExecutionStatus` | Convenience API that reconstructs graph, workspace, and coordinator. |
| `_deterministic_route()` | Graph node and validated `NodeResult` | Zero- or one-element next-node list | Ensures route comes only from graph and declared outcome. |
| `_control_for_error()` | History error code | Control field name | Replays failure policy during resume; missing input and invalid output are specialized, all others use `on_error`. |

The coordinator catches ordinary invocation exceptions but intentionally does not catch `BaseException` values such as `KeyboardInterrupt`.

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
| `load_agent_model_profiles` | `agent.model_config` | Stable import for model configuration loading. |

## `src/executor/agent/model_config.py`

This module loads editable agent model profiles from TOML and defines no classes.

| Function or constant | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `PROJECT_ROOT` | Module location | Repository root path | Builds a location independent of the process working directory. |
| `DEFAULT_AGENT_MODEL_CONFIG` | Project root | `config/agents.toml` path | Default profile source. |
| `load_agent_model_profiles()` | Optional TOML path | Dictionary of agent names to normalized `model` and `profile_key` strings | `ExecutionCoordinator` selects the `executor` profile; `NodeExecutor` uses both values. |

The loader requires a non-empty `[agents]` table. Each profile accepts only `model` and optional `profile_key`; unknown keys and blank/non-string values are rejected. `profile_key` defaults to the model string.

## `src/executor/agent/deepagent.py`

This module builds the isolated model runtime for each node attempt.

### Classes

| Class | Responsibility | Input | Output/state | Why and where needed |
| --- | --- | --- | --- | --- |
| `DeepAgentConfigurationError` | Report invalid model profile or attempt configuration. | Message | `ValueError` subtype | Fails before unsafe or ambiguous agent construction. |
| `_BoundSkillsIndex` | Minimal backend that lists only current-node bound skill directory names. | Sequence of names | `BackendProtocol` implementation with root-only `ls()` | Prevents skill enumeration outside declared bindings. |
| `NodeExecutor` | Reuse stable workspace/checkpoint resources while creating a fresh bounded Deep Agent per attempt. | Workspace and model profile mapping | Model identity, SQLite saver, prompt, workspace backend, memory source, per-node resource cache | Semantic execution boundary called by coordinator. |

### `NodeExecutor` operations

| Operation | Input | Output or side effect | Why and where needed |
| --- | --- | --- | --- |
| Constructor | Workspace and model profile | Registers restrictive harness profile, opens SQLite checkpointer, reads prompt, creates workspace backend | Establishes stable resources once per coordinator. |
| `run_attempt()` | `NodeExecutionSpec`, attempt number, input messages | Raw Deep Agent invocation result | Builds current system prompt, resources, and structured response contract for one attempt. |
| `has_attempt_checkpoint()` | Node ID and attempt | Boolean | Resume detects invocation state not represented in finalized history. |
| `_resources_for()` | Effective node specification | Backend, permissions, optional skills search roots | Caches per-node skill mounts while using current workspace files at access time. |

### Module function

| Function | Input | Output | Why and where needed |
| --- | --- | --- | --- |
| `filesystem_permissions()` | Workspace and optional bound skill names | Ordered list of `FilesystemPermission` rules | Fail-closed read/write boundary for model-initiated filesystem operations. |

### Agent construction inputs and outputs

| Aspect | Current value |
| --- | --- |
| Model | `model_profile["model"]` |
| Stable prompt | Workspace `.agents/executor.md` |
| Variable prompt | Result of `assemble_node_instruction()` |
| Tools | Empty list |
| Subagents | Empty list; general-purpose subagent disabled in harness profile |
| Excluded harness tool | `execute` |
| Memory source | Workspace `/memory.md` |
| Backend | Workspace filesystem, optionally composed with only bound skills |
| Response format | `NodeResult` |
| Checkpointer | SQLite at `audit/langgraph-checkpoints.sqlite` |
| Invocation thread | `<execution_id>:<node_id>:<attempt>` |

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

