# Evaluator module reference

This reference covers the general-purpose classes and functions implemented in `src/evaluator`. Field-level contracts and saved JSON are described in the [data model](data-model.md); lifecycle and ownership are described in the [architecture](architecture.md).

## Public package exports

[src/evaluator/__init__.py](../../src/evaluator/__init__.py) exports `Evaluator`, `EvaluatorConfig`, `EvaluationGroup`, `Agent`, `AgentFlow`, `BaselineDeepAgent`, `AgentRequest`, `RequestDocumentSpec`, `ConversationMessage`, `AgentReport`, `Benchmark`, `PreparedCase`, `BenchmarkResult`, `BenchmarkRun`, `EvaluatorTool`, `Tool`, `index_tools`, `build_base_tool`, `build_base_tools`, `evaluate`, `ModelProvider`, `PolicyGraph`, `create_eval_run_dir`, `save_run_results`, and `save_summary`. Optional interaction exports are `ToolSession`, `ModelConversation`, `ToolCallRecord`, and `TrajectoryMessage`. Benchmark integrations are not imported by this package. Top-level imports do load the AgentFlow executor dependencies; concrete model providers are loaded only when selected.

## evaluator.py, cli.py, and registry.py

[evaluator.py](../../src/evaluator/evaluator.py) defines `Evaluator(config)`, the Pydantic `EvaluatorConfig`, the native `EvaluationGroup` boundary, and the `BenchmarkFactory` callable type. `validate()` resolves configuration/selections/graphs without clients or writes; `run()` owns the entire batch: artifact initialization, preflight, scheduling, and result collection. Its private `_run_job(position)` worker runs one agent/task job, including fresh retries and model scopes; `publish()` saves atomic progress. Subclasses implement `prepare()` and optionally `preflight()`, and declare `config_type`, `model_roles`, and native progress `metrics`.

[cli.py](../../src/evaluator/cli.py) provides `main(argv=None)`, `run_with_progress(evaluator, *, progress_interval=120)`, `format_progress(progress)`, and `python -m evaluator.cli`. `ProgressDisplay` uses Rich Live to keep a bounded in-memory event panel, one overall progress bar, and one aggregate status row. Every event identifies its severity, emitting task or evaluator phase, source, and message. Repeated warning records from the same task and source are counted rather than duplicated. `_route_runtime_events()` routes Python warnings and warning-level console logs into the panel without file persistence; redirected output receives normal warnings and one terminal row per task. Console output and `--progress-interval SECONDS` belong to this CLI module; it reports atomic progress snapshots while the evaluator runs silently. It reads TOML and `--set KEY=TOML` overrides, loads a registered subclass, and delegates validation/execution. [registry.py](../../src/evaluator/registry.py) defines `BenchmarkRegistration(evaluator="module:Class")` and `load_registry(path=DEFAULT_REGISTRY)`. Reading the registry imports no native code; `load()` imports only the selected class and checks that it inherits `Evaluator`. The default registry is user-owned `benchmark/configs/benchmarks.toml`. See [registered evaluators](instructions.md) for settings, subclass responsibilities, and saved artifacts.

## providers.py and graph loading

Source: [providers.py](../../src/evaluator/providers.py). This optional service reuses `codex_provider`, `openrouter_provider`, `aws`, and LangChain AWS instead of duplicating their connection settings or implementing a provider registry. The shared evaluation loop still accepts caller-created agents and benchmarks.

| Member | Inputs and output | Behavior |
| --- | --- | --- |
| `ModelProvider(provider=None, *, roles=("agent", "simulator", "judge"), model_ids=None, reasoning_effort=None, config_path=DEFAULT_MODEL_CONFIG)` | Provider selection and optional settings | Read the existing agent TOML; default the provider, model IDs, and Codex/OpenRouter reasoning from it. Explicit provider selection accepts `codex`, `aws`, `sagemaker`, or `openrouter`. Per-role overrides replace only the named models. Roles are arbitrary distinct nonempty names. AWS connection settings use `aws_service.load_aws_settings()`. Construction creates no clients. |
| `open()` | Context manager → role-to-model dictionary | Create private LangChain models for the scope. Codex and OpenRouter use one client per role; AWS roles share a scope-local Bedrock client and SageMaker roles share a scope-local SageMaker Runtime client. OpenRouter enters its SDK's synchronous context manager. Cleanup runs on exit, including partial setup failures. Multiple scopes may run in separate threads. |
| `provenance` | Property → JSON-compatible mapping | Resolved provider, profile, role models, Bedrock/SageMaker inference params, Codex/OpenRouter reasoning, and AWS region; no credentials. |
| `profile_key` | Attribute → `str \| None` | Matching AgentFlow harness key: `codex`, `amazon_bedrock`, or `openrouter`. `None` for `sagemaker`, which lets AgentFlow derive the key from the resolved model. |

`DEFAULT_MODEL_CONFIG` points to the repository's `config/agents.toml`. Model defaults use `agents.executor.models.<provider>`; `sagemaker` falls back to `agents.executor.endpoint_name`, and its role model IDs are endpoint names. `aws` and `sagemaker` roles also apply `agents.executor.params` as inference settings, such as `max_tokens`. If `agents.hook.params` is a nonempty table, its settings apply to the hook role instead, read by the same `_agent_params` validation used for the executor; otherwise the hook role reuses the executor's model and params. Codex/OpenRouter reasoning uses `agents.executor.reasoning.<provider>`. Codex falls back to `low`; OpenRouter leaves reasoning unspecified when omitted. OpenRouter credentials are loaded by its existing factory when the scope opens. Unknown providers, invalid roles, unknown override keys, a non-table `agents.executor.params` or `agents.hook.params`, and empty model IDs raise `ValueError`. Configuration and provider failures propagate.

`EvaluatorConfig.provider_config` is a `Path`, and `ModelProvider.config_path` accepts a string or path. The CLI separates the `openrouter` table from benchmark settings and passes the same TOML file path to `ModelProvider`, allowing one file to hold the experiment configuration. A separate provider file is also supported. `tomllib.loads()` converts TOML tables to dictionaries when each loader reads the file; those internal dictionaries do not change the path-only configuration contract. Gemma 4 26B A4B defaults to `only = ["google-vertex/global"]` with `allow_fallbacks = false`, regardless of role. An explicit `[openrouter."google/gemma-4-26b-a4b-it".provider]` table overrides this default, including an empty table to restore OpenRouter default routing. Other models without an entry use OpenRouter default routing. Other services ignore this section. The top-level `provider` selects the service, whereas the nested `provider` table contains OpenRouter hosting preferences; the names occupy different scopes. Resolved routing is included by role in provenance under `openrouter_provider`.

The scope owns cleanup: finish agents, simulators, and judges before leaving `open()` and do not independently close its models. Role names carry no benchmark-specific behavior. The service has no task, scoring, scheduling, or persistence logic.

`PolicyGraph` reexports the [executor graph class](../../src/executor/graph.py). `PolicyGraph.load(Path(source))` loads and validates the graph package, including any overlay binding, without modifying source files. The loaded object can be reused by AgentFlow instances with separate execution workspaces.

## contracts.py

Source: [contracts.py](../../src/evaluator/contracts.py).

| Class or member | Inputs and output | Responsibility and behavior |
| --- | --- | --- |
| `RequestDocumentSpec` | Required name, media type, bytes | Frozen boundary model for one visible attachment. |
| `ConversationMessage` | Required user/assistant role and text content | Exported strict frozen model for delivered public dialogue. |
| `ConversationTurn` | Optional public reply; active/completed/max_turns status | Strict frozen result of case-owned baseline text delivery. |
| `AgentRequest` | Required task ID and execution ID; optional text/documents/conversation and customer_turn callbacks | Visible inputs for one case; callbacks excluded from serialization. |
| `AgentRequest.messages(mode="full")` | Optional full/latest selection → role/content dictionaries | Read and validate current public dialogue; prepend static text. Latest selects only the most recent user message. |
| `AgentReport` | Required execution ID/status; optional output/history/artifacts/diagnostics | Agent-owned outcome, independent of benchmark scoring. |
| `AgentReport.read_output()` | No arguments → `str` | Prefer inline output, otherwise read the memory artifact; return empty on missing reference or an `OSError`. |
| `AgentReport.read_scoring_response()` | No arguments → `str` | Prefer nonempty output, otherwise the last completed history entry's result summary. No memory fallback; absent history or no matching result yields empty text. Declared artifact failures propagate. |
| `AgentReport.read_tool_calls()` | No arguments → `list[dict[str, Any]]` | Read inline messages followed by declared AgentFlow per-node audits. Preserve `tool_calls`, `invalid_tool_calls`, argument text, order, and repeats. A nonempty trace without calls yields an empty list; missing history and artifact failures propagate. |
| `BenchmarkResult` | Required execution ID/score; optional native IDs/components/reason/diagnostics | Benchmark-owned outcome. |
| `BenchmarkRun` | Report/result tuples → aggregate model | Keeps the two record sequences separate and in caller-provided order. |
| `Agent` | Abstract base | Contract implemented by both execution architectures. |
| `Agent.name` | Property → `str` | Defaults to the concrete class name; subclasses can override it for provenance. The writer does not insert it automatically. |
| `Agent.run(request, tools)` | Async abstract method → `AgentReport` | Execute a single prepared case; tools are supplied separately from the request. |
| `PreparedCase.__init__(tools, *, text="", documents=())` | Tool sequence and visible inputs | Rejects duplicate names and non-tool entries, retaining the original tool objects in a tuple independent of the input list. Stores visible inputs without an execution ID or workspace; subclasses own native state. |
| `PreparedCase.open()` | No arguments → `None` | Default no-op. Runs after the loop owns the case and before request construction; opening failures still allow finalization and cleanup. |
| `PreparedCase.conversation()` | No arguments → `Sequence[ConversationMessage]` | Default empty. Optional read-only projection of initial and live public dialogue, valid until cleanup. |
| `PreparedCase.customer_turn` | Optional callable: text or None → `ConversationTurn` | Default None. Text delivers one customer exchange; None reads status without a model request. The baseline uses it internally in place of ask_customer. The case owns recording and limits; AgentFlow keeps its tool interface. |
| `PreparedCase.evaluate(report)` | Abstract method → `BenchmarkResult` | Score the agent using case-owned native state and criteria. |
| `PreparedCase.close()` | No arguments → `None` | Default no-op; override to release case resources. Called after execution/scoring even on failure. |
| `Benchmark.task_id(case)` | Native case → nonblank `str` | Required stable source identity, shared across repeated trials. |
| `Benchmark.native_ids(case)` | Native case → `Mapping[str, JsonValue]` | Optional JSON identity metadata, default empty. Captured before preparation and preserved on all results. |
| `Benchmark.cases()` | Abstract method → `Iterable[Any]` | Enumerate executions in a stable integration-defined order. |
| `Benchmark.prepare_case(case)` | Native case → `PreparedCase` | Abstract method for allocating isolated visible inputs and native state. |
| `Benchmark.finalize_result(case, prepared, result)` | Native case, optional prepared case, result → `BenchmarkResult` | Optional diagnostic finalization once before cleanup. Default returns the result. Must preserve captured identity; failures add secondary diagnostics to the original result. |
| `Benchmark.evaluate(agent)` | Async method → `BenchmarkRun` | Delegates to the shared loop through a local import to avoid a module cycle. |
| `Tool` | Alias | Refers to `EvaluatorTool` from `tools.py`; it is not a second wrapper type. |

## tools.py

Source: [tools.py](../../src/evaluator/tools.py).

| Class or function | Inputs and output | Behavior |
| --- | --- | --- |
| `EvaluatorTool` | Name, description, callable, optional Pydantic argument schema | Frozen dataclass holding the actual case callable. |
| `EvaluatorTool.__post_init__()` | Dataclass fields → validation | Reject blank names and non-callable implementations. |
| `index_tools(tools)` | Iterable of evaluator tools → `dict[str, EvaluatorTool]` | Preserve input order and original tool objects; reject duplicate names and non-tool entries. The caller owns the returned mapping. No global registration or dispatch. |
| `build_base_tool(tool)` | `EvaluatorTool` → LangChain `BaseTool` | Creates `StructuredTool.from_function` using the supplied name, description, function, and schema. Without a schema, LangChain infers it. |
| `build_base_tools(tools)` | Iterable of evaluator tools → list of `BaseTool` | Validates the collection with `index_tools`, then converts in order. |

The conversion is shared evaluator infrastructure. It does not import the executor or instantiate a benchmark environment. Runtime tool exceptions follow the consuming agent framework's handling; the wrapper does not add its own retry policy.

### Optional tool execution and recording

Prepared cases can use these helpers from `evaluator.tools` independently of the shared loop. `ToolCallRecord` and `TrajectoryMessage` define their [records](data-model.md#optional-interaction-records). No benchmark source, environment, prompt, or reward rule is imported.

| Member | Inputs and output | Behavior |
| --- | --- | --- |
| `ToolSession(tools, *, before_turn=None)` | Role-to-tool sequences and optional availability check | Own role-specific indices, a reentrant `lock`, `trajectory`, `execution_error`, and `closed`. The caller owns domain state and model clients. |
| `wrap_tool(role, name)` | Tool identity → `EvaluatorTool` | Preserve name/description/schema, generate call IDs, and route execution through this session. |
| `process_turn(message)` | `TrajectoryMessage` → tuple of result messages | Validate availability, call IDs and arguments; execute serially; freeze recorded inputs/results. Text-only turns return no results. `ToolException` and invalid arguments become error results; unexpected failures set a type-only error and propagate. |
| `close()` | No arguments | Block future turns and clear tool indices; retain the transcript. Call from the prepared case's cleanup. |
| `serialize_tool_result(value)` | JSON/text, nested Pydantic models, or dates → string | Freeze results as text; reject unsupported/nonfinite JSON values. |
| `validate_trajectory(messages)` | Tuple of conversation records → `None` | Require unique IDs per role and exactly one paired result per call. Incomplete failed turns can remain available for diagnostics without passing this complete-trajectory check. |

Availability checks run before recording. Unexpected failures retain preceding mutations and a generic failed result for the current call; later calls in that batch do not run. No retry, rollback, or state restoration occurs. Native code must translate expected business errors to `langchain_core.tools.ToolException` and perform any synchronization around its own function. The benchmark decides termination, scoring consequences, and which transcript content is persisted.

## interaction.py

Source: [interaction.py](../../src/evaluator/interaction.py). Model conversations use the tool records and schema conversion from `evaluator.tools`, delegating execution and recording to the caller's callback.

| Member | Inputs and output | Behavior |
| --- | --- | --- |
| `ModelConversation(model, system_prompt, *, process_turn, tools=(), max_tool_turns=20, speaker="assistant", partner="user")` | Caller model, prompt, execution callback, and role mapping | Bind visible tools and maintain model context. `process_turn` is the single execution/recording owner. |
| `prefill(history)` | Sequence of text-only `TrajectoryMessage` values | Record history and map speaker/partner into AI/Human messages without model calls. |
| `respond_to(text)` | Partner text → reply string or `None` | Process tool batches until text, a stop response, or exhaustion. Preserve original call IDs and error statuses in model context. Exhaustion sets `limit_reached`; subsequent responses return `None` without invoking the model. |
| `is_stop(text)` | Text → boolean | Default false. Subclasses can recognize native stop text without embedding benchmark rules in the shared loop. |

## evaluate.py

Source: [evaluate.py](../../src/evaluator/evaluate.py).

### evaluate(benchmark, agent)

Returns `BenchmarkRun` asynchronously after visiting each native case serially. It validates `task_id(case)` and JSON metadata from `native_ids(case)`, captures identity, allocates an execution ID, calls `prepare_case(case)`, and then calls `prepared.open()`. After constructing `AgentRequest`, it executes the agent and scores reports other than exact `status="failed"`. Every ordinary outcome passes through `finalize_result` once before the returned case is closed once in `finally`. One report/result pair is appended with the captured identity. Invalid identity hooks fail before execution; report and scoring identity conflicts become phase-specific failures. Finalization conflicts retain the original result with secondary diagnostics. Cancellation propagates after cleanup. The loop creates no files or directories.

An agent-returned failed report is preserved, including its history/artifacts. The loop produces a zero-score `agent_error` result with report diagnostics and skips case scoring. A raised agent exception instead creates a new failed report with diagnostics but no partial history. No model client is created or closed by the shared loop.

| Internal function | Inputs and output | Purpose |
| --- | --- | --- |
| `_failure_result(execution_id, phase, error)` | Identity, phase, exception → `BenchmarkResult` | Zero score, `<phase>_error`, and structured phase/type diagnostics without exception text. |
| `_failure_report(execution_id, phase, error)` | Identity, phase, exception → `AgentReport` | Failed execution report with the same phase/type details. |
| `_record_secondary_failure(result, phase, error)` | Existing result, phase, exception → `BenchmarkResult` | Adds `finalization_error` or `cleanup_error` without replacing the primary outcome. |
| `_validate_result(result, execution_id, native_ids)` | Result and captured identity → `None` | Rejects conflicting execution or native identifiers from scoring/finalization. |

These helpers are implementation details. Integrations should use `Benchmark.evaluate` or the exported `evaluate` function rather than call the private failure helpers.

## agentflow.py

Source: [agentflow.py](../../src/evaluator/agentflow.py).

### AgentFlow constructor

`AgentFlow(policy_graph_package, *, model, model_id=None, hook_model=None, profile_key="aws", tracking=None, workspace_store_root=None, conversation_mode="full", node_recursion_limit=None)` loads a package path immediately or uses an already-loaded `PolicyGraph`.

| Parameter | Meaning |
| --- | --- |
| `policy_graph_package: str \| Path \| PolicyGraph` | Existing package path or already-loaded graph. |
| `model: BaseChatModel` | Required node-execution model instance; supplied by the caller. |
| `model_id: str \| None` | Optional model identifier passed to executor and hook construction. |
| `hook_model: BaseChatModel \| None` | Optional separate hook model; defaults to the node model. |
| `profile_key: str \| None = "aws"` | Harness registration key for both executor and hooks. Explicit `None` infers each model's provider separately. |
| `tracking: TrackingSettings \| None` | Executor tracking configuration; omitted value creates default `TrackingSettings`. |
| `workspace_store_root: str \| Path \| None` | Parent of task directories for all AgentFlow calls; set to the evaluation folder's `cases/` path for co-location. |
| `conversation_mode: Literal["latest", "full"] = "full"` | Dialogue selected at each node attempt. Full retains all public speech; latest selects the most recent user message. Brief task text is always included. |
| `node_recursion_limit: int \| None = None` | Optional positive LangGraph step limit passed to NodeExecutor for each node attempt. When None, AgentFlow omits the argument and uses NodeExecutor's default. The effective value appears in report diagnostics. |

An invalid graph raises during construction. Harness keys should match the supplied models; the key does not configure authentication.

| Member | Inputs and output | Behavior |
| --- | --- | --- |
| `_to_run_request(request)` | Static conversion → executor `RunRequest` | Copies brief task text, converts attachments, and retains them when present. Dialogue-only requests use an initial public-dialogue rendering for the executor's input record. |
| `run(request, tools)` | Async method → `AgentReport` | Creates an isolated workspace, opens a checkpointer, and assembles a case-specific node executor with the existing hook/coordinator constructors. Runs synchronously and returns status, conversation mode, and workspace/memory/history paths. The context closes the checkpoint connection. |
| `aclose()` | Async method → `None` | Calls available synchronous `close()` methods on distinct model objects. Does not delete workspaces. |
| `__aenter__()` | Async context entry → same AgentFlow instance | No new resources are allocated by entry itself. |
| `__aexit__(*exc_info)` | Async context exit → `None` | Calls `aclose()` and does not suppress the body exception. |

Policy execution details belong to the [executor module reference](../executor/module-reference.md). There is no resume method on the evaluator AgentFlow API. Each call initializes the requested execution directory; reusing a populated directory fails. Allocate another ID for a new attempt.

The reusable assembly API is `executor.runtime.create_coordinator`, also used by the executor CLI. It receives workspace, models, checkpointer, model IDs, profile keys, native LangChain tools, and tracking settings and returns a coordinator. Workspace initialization, checkpoint lifetime, and model cleanup remain with callers. It has no evaluator imports or custom context-manager implementation.

AgentFlow imports `NodeExecutor` from `executor.node_executor` and `HookExecutor` from `executor.hook_executor`, then passes them to `ExecutionCoordinator` as `node_executor` and `hook_executor`. The case-specific node executor overrides only `run_attempt` and prepends current `request.messages(conversation_mode)` to the coordinator's input messages before calling `super()`. Agent construction remains in `executor.agent` and follows the node's configured agent type. `ModelProvider` continues to own model selection and client lifetime independently of that agent type. See [public conversation input](README.md#public-conversation-input) for assembly and ownership.

## baseline.py

Source: [baseline.py](../../src/evaluator/baseline.py).

### BaselineDeepAgent constructor

`BaselineDeepAgent(model, *, system_prompt, max_steps)` accepts a caller-owned `BaseChatModel`, policy/instructions string, and positive graph recursion budget. A budget below one raises `ValueError`. It does not load a graph, create a filesystem workspace, or configure a provider. The caller is responsible for model cleanup.

### BaselineDeepAgent.run(request, tools)

Creates a fresh DeepAgent per case, converts benchmark tools, and supplies `subagents=[]` plus the configured system prompt. Text-only requests remain a single text message. Attached documents become labeled LangChain content blocks in that initial user message: UTF-8 text for supported text media, base64 image blocks for images, and base64 file blocks for other binary content. No executor helper or document-access tool is used.

The complete initial public dialogue follows text/attachments as ordinary AI/Human messages. The continuing DeepAgent loop retains later messages and tool results. There is no conversation-mode selection or corresponding report diagnostic.

Runs `agent.stream(..., stream_mode="values")` with `recursion_limit=max_steps`, retaining the latest emitted messages. On completion it returns status `completed`, the last message's text, and serialized history. A caught streaming exception returns status `failed`, empty output, the available history, and phase/type diagnostics without exception text. Setup or input-conversion exceptions propagate to the shared evaluator. No result files are written here.

DeepAgent owns the model/tool iteration: multiple customer exchanges can occur inside a single `run`. It is not a manual loop around repeated invocations, and later `run` calls do not inherit a previous case's state. Native customer termination rules must be supplied by the integration.

## results.py

Source: [results.py](../../src/evaluator/results.py).

The package also exports `create_eval_run_dir` for locating execution artifacts before evaluation. It validates directory names, accepts an optional ID, reserves a numbered run directory when omitted, and creates `cases/`; explicit IDs fail on collision. It does not serialize results. See [run persistence](README.md#saving-results) for the complete usage example.

### save_run_results(run, output_dir, provenance)

Accepts a `BenchmarkRun`, `Path`, and JSON-serializable provenance mapping; returns a list of summary dictionaries. It pairs report/result sequences with strict length and execution-ID checks, and creates an exclusive directory for each case. Optional nonnegative numeric indices/trials select `task_<index>` and trial directories. Without an index, it uses `execution_<escaped execution_id>` and leaves absent index/trial fields null. It writes the merged `result.json`, then the group's `summary.json` through `save_summary`.

Inline report history takes precedence; otherwise a history artifact is read as JSON. `read_output()` supplies the saved answer. The writer preserves benchmark-specific native identifier names and component scores. It does not generate source indices, copy artifacts, calculate costs, or invent provenance. Existing case directories raise `FileExistsError`; invalid identifiers, unreadable history, non-JSON values, and filesystem errors propagate to the caller. Earlier writes are not rolled back.

### save_summary(records, output_dir)

Accepts a sequence of mappings and a `Path`; creates the output directory if needed, writes the complete sequence to `summary.json`, and returns that file's `Path`. Existing summary content is replaced. A caller can combine the summary lists from several `save_run_results` calls and write one experiment-level summary.

## Benchmark integrations

Benchmark-specific implementation and usage are documented outside the shared evaluator. See the [tau2 integration documentation](../benchmarks/tau2/README.md).
