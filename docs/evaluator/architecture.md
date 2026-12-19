# Evaluator architecture

The evaluator separates three responsibilities: a benchmark prepares and scores a case, an agent executes the visible request, and a shared writer saves their outputs. Both AgentFlow and BaselineDeepAgent implement the same agent contract.

## Components and dependencies

```mermaid
flowchart TD
    B[Benchmark.cases and prepare_case] --> P[PreparedCase: visible inputs and tools]
    P --> E[Shared evaluate loop]
    E --> A[Agent.run]
    A --> G[AgentFlow: executor workspace and graph]
    A --> D[BaselineDeepAgent: direct DeepAgent loop]
    G --> R[AgentReport]
    D --> R
    R --> S[PreparedCase.evaluate]
    S --> X[BenchmarkResult]
    R --> W[BenchmarkRun and shared result writer]
    X --> W
```

| Component | Owns | Does not own |
| --- | --- | --- |
| Benchmark integration | Dataset selection, repetition, case identity, customer/native state, tools, scoring | Agent architecture and shared JSON output logic |
| User-owned registry | Names of importable Evaluator subclasses | Native benchmark implementation or scheduling |
| Evaluator base class and command | Shared configuration validation, graph/model setup, registered class loading, worker pool, retries, progress, saved attempts | Native datasets, policy logic, tools, or scoring |
| Shared evaluation loop | Serial execution order, failure outcomes, prepared-case cleanup, aligned report/result sequences | Benchmark-specific scores, environments, model setup |
| Centralized provider and shared model telemetry | Configuration, model construction, scoped resources, client cleanup, automatic scoped model attribution/usage and session snapshots | Agent loops, evaluator role mapping, tasks, scoring, graph preparation, scheduling |
| Optional ToolSession, owned by a prepared case | Tool indices, serial execution, call/result identity, frozen transcript, execution errors | Domain state, native synchronization, business-error classification, scoring |
| Optional ModelConversation | Fixed session-selected model context, one tool binding, role mapping, bounded response/tool batches, session-backed attribution/usage | Tool execution, native prompts/stop rules, client lifetime |
| AgentFlow | Translation into executor requests, case workspaces, executor/hook construction, artifact references | Benchmark-native answers and scoring |
| BaselineDeepAgent | Direct model/tool loop, attachment messages, emitted conversation history | Policy graphs, executor document tools, native benchmark scoring |
| Shared writer | `result.json`, per-group summary, common persistence fields | Model execution and automatic provenance discovery |

The baseline implementation and shared evaluator contracts have no direct
executor imports; model attribution and usage types come from
`provider.telemetry`. Package exports use ordinary eager imports, so importing
`evaluator` also loads its graph-backed classes and their executor dependencies.
Baseline execution does not call executor or AgentFlow; import-time isolation is
not required. Tau2 integration code lives in `benchmark/integrations/tau2` and is
imported explicitly by callers.

## Case lifecycle

1. `Benchmark.cases()` yields native cases in the integration's chosen order.
2. The loop captures `benchmark.task_id(case)` and a copy of optional `benchmark.native_ids(case)`, then assigns an execution ID. Extra identifiers remain benchmark-owned metadata; the loop requires no index or domain schema.
3. `prepare_case(case)` returns an isolated case. The loop takes ownership, calls its optional `open()`, and constructs the validated `AgentRequest`. An opening failure leaves the case available for diagnostics and cleanup.
4. The loop calls `await agent.run(request, tools)`, then `PreparedCase.evaluate(report)` unless the report has exact status `failed`. Ordinary failures produce a corresponding failure result.
5. `benchmark.finalize_result(case, prepared, result)` runs once before cleanup. Its default returns the result unchanged. Overrides can attach native diagnostics; preparation failures pass `prepared=None`. It does not retry execution or scoring.
6. A `finally` block closes each returned case once. The loop appends one report/result pair with the captured identifiers, then proceeds to the next case. Callers can save directly without a result-repair pass.

The default `PreparedCase.open()` is a no-op. Integrations that construct everything during preparation need no override; resources allocated before preparation returns remain that method's responsibility. Cancellation propagates after cleanup and does not manufacture a completed result. If cleanup also fails, its exception type is attached to the original interruption using Python's `add_note()` as `cleanup_error: <exception type>`. Ordinary secondary failures stay in result diagnostics; the loop emits no logs.

The loop is serial. Although its API is async, current AgentFlow and baseline execution use synchronous model/executor calls internally; it is not a concurrent case scheduler. Each evaluation assigns fresh attempt IDs without allocating files. Direct agent calls must supply distinct execution IDs for separate attempts.

## AgentFlow execution

The tool boundary uses the existing `EvaluatorTool` values and `PreparedCase` base. A case binds its implementations to its own state and passes the exposed tools to `PreparedCase.__init__`, which checks name uniqueness and retains an ordered tuple. `index_tools` provides ordinary name lookup where needed, with separate indices for distinct cases or roles. The shared loop passes the same tuple into `Agent.run`; it does not dispatch domain calls or interpret benchmark events.

```mermaid
flowchart LR
    C["PreparedCase: state and bound tools"] --> T["Validated tool tuple"]
    T --> A["AgentFlow.run"]
    A --> L["build_base_tools: LangChain tools"]
    L --> N["Existing coordinator / node executor"]
    N -->|model tool call| F["Original case-bound callable"]
    F -->|mutate / record| C
    F -->|return result| N
```

Tool names identify existing callables; neither lookup nor conversion imports their source locations. State stays reachable through the bound callable and stays out of `AgentRequest`. The case chooses role permissions and owns synchronization and evidence. It may delegate execution/recording to a shared `ToolSession`; agent callables and a `ModelConversation` then use that same session. Native synchronization and expected-error translation remain inside the supplied domain functions, and an optional availability check enforces native termination. The shared evaluation loop does not instantiate or interpret these optional helpers. The executor receives its existing tool list alongside its built-in tools. Per-node tool selection is a future executor change and is not implemented by the evaluator.

The constructor loads and validates a graph package path or accepts an already-loaded `PolicyGraph`, and stores the workspace location. Each `run` passes `<workspace_store_root>` straight to the executor's existing `workspace_store_root` argument, so the executor creates its normal `<policy_id>/<executor_id>/` subtree there. Runs sharing a store must start in different seconds, because the executor names workspaces by second. AgentFlow opens its checkpointer through LangGraph's `SqliteSaver.from_conn_string` context manager and assembles the existing `ExecutionCoordinator` and `HookExecutor` with an evaluator-owned `NodeExecutor` subclass. The subclass adds public request messages through `run_attempt(messages=...)` before delegating to the original method. The checkpoint connection closes on context exit, including errors. The returned report preserves the request's attempt ID and points to workspace, memory, and history artifacts rather than copying executor history into chat messages.

Harness keys are derived from each resolved handle's model, so executor and hook models can use different providers.

AgentFlow borrows its provider session. `run`, `aclose()`, and async context exit leave it open. A provider session closes its models/clients after execution and scoring finish. Each run closes its own checkpoint connection on context exit. See the [executor architecture](../executor/architecture.md) for graph routing, hook behavior, and workspace internals.

## Optional model setup

The evaluator imports `ModelProvider` directly from `provider`; there is no evaluator-specific provider class. `Evaluator.validate()` maps declared roles to configured models and aliases, applies agent/hook role defaults, and records safe role provenance without clients. Before any job, `run()` builds every selected role model once, so a model that cannot be built stops the run early. Each task attempt then opens its own provider session and passes it, with `model_selections`, to the benchmark factory, which resolves its own role-scoped models. The session stays open through scoring and owns cleanup, including partial initialization failures. Direct callers likewise resolve `ModelSelection` values in a provider session; the shared evaluation loop accepts their agents and benchmarks.

Every `Benchmark` accepts `provider_session` and `model_selections` through its base constructor, so a factory is simply `partial(MyBenchmark, native_args...)`; benchmarks that need no secondary model ignore them. Tau2 and Smart Dispute use a separate fixed model scope per simulator. Tau2 judges resolve once per scoring call, with preflight in a separate scope. Model records and usage stay under benchmark diagnostics, separate from the agent's own accounting.

## Public conversation input

Conversational prepared cases expose a read-only public projection through `conversation()`. The shared loop passes that source on `AgentRequest`; brief task text and attachments remain separate, while policy rules belong in graph/node prompts or baseline system configuration. AgentFlow reads `request.messages(conversation_mode)` at each node attempt, including retries. Full mode supplies every delivered message; latest supplies only the most recent user message. The baseline reads the complete initial dialogue and retains later exchanges in its continuous agent loop. The benchmark keeps the complete transcript for scoring. All adaptation lives in the evaluator; see [public conversation input](README.md#public-conversation-input).

## Baseline conversation and documents

The constructor accepts a model, a caller-supplied system prompt, and a positive `max_steps` budget. Each case gets a fresh `create_deep_agent(..., subagents=[])`. DeepAgent supplies its normal prompt, middleware, and tools in addition to the case tools. There is no AgentFlow graph or node routing.

`stream(..., stream_mode="values")` starts with the request inputs and complete initial public dialogue, then executes the full model/tool loop. An AI message can contain a customer-interaction tool call; the framework executes the callable, appends a tool result linked by its call ID, and invokes the model again with accumulated state. A single `run` can therefore contain many customer exchanges. It normally finishes when the model returns without tool calls. The baseline does not enforce benchmark-specific customer stop conditions.

Request text and documents become the initial user message, followed by the complete initial public dialogue. Subsequent model/tool messages remain in the running DeepAgent conversation. Text, JSON, XML, and YAML attachments are decoded as UTF-8; images and other binary files use standard base64 content blocks. Filename labels and binary filename metadata are retained. Attachments are passed in full, not paged through document tools. Provider support and model context limits apply; the baseline does not convert Office documents or PDFs to text.

## Failures and history

| Failure | Shared-loop behavior |
| --- | --- |
| Preparation raises | Create failed report and zero-score `preparation_error`; continue. No prepared case is available to close. |
| Opening raises | Create failed report and zero-score `preparation_error`; finalize using the returned case and then close it. |
| Agent raises before returning a report | Create failed report and zero-score `agent_error`; close the case. |
| Agent returns `status="failed"` | Retain its report/history, record zero-score `agent_error`, skip normal scoring, and close the case. |
| Scoring raises | Preserve the agent report and record zero-score `evaluation_error`. |
| Finalization raises or changes captured identity | Retain the original result and add `finalization_error` diagnostics; still close the case. |
| Cleanup raises | Add `cleanup_error` diagnostics to the existing outcome without replacing the primary score/error. |

The execution ID and native identifiers are available before preparation, so failures retain the same identity as successful cases. Missing or blank task IDs and conflicting identity-hook task IDs fail before execution. Scoring and finalization cannot replace captured identifiers. The bridge and baseline record caught exceptions as `phase` and `exception_type`, without exception text. Secondary failures use `finalization_error` or `cleanup_error` containing `exception_type`. Custom agents remain responsible for the contents of their returned reports, which the bridge preserves.

The baseline retains the latest emitted message-state reference and serializes once at success or caught execution failure. A failed report has empty final output and an error diagnostic. It can contain an unanswered tool call. Unfinished model responses and parallel tool results not yet present in an emitted state are not recovered. Input conversion and agent construction occur before this streaming catch; their exceptions are handled by the shared loop and may lack history. This is in-memory failure capture, not process-crash recovery.

## Persistence

`evaluate` performs no filesystem operations. AgentFlow owns workspace creation; a baseline returns its output and history in memory. `save_run_results` merges paired reports and scores into the [shared output format](data-model.md), and `save_summary` can combine summary entries across groups. Optional numeric source indices/trials select `task_<index>` and trial directories; cases without an index use `execution_<escaped execution_id>/result.json`. No source index is invented.

A runner can reserve a directory using `create_eval_run_dir` and configure AgentFlow with `workspace_store_root=output / "cases"` before evaluation. Afterward, `save_run_results` writes case records beside that subtree. Provenance is stored in each record; there is no separate manifest or whole-run serialization. See [run persistence](README.md#saving-results) for the layout.

Saving is synchronous and happens after evaluation in the current runner. Existing case output directories are rejected. Writes are not transactional: a save error can leave earlier cases or a newly created case directory on disk. `save_summary` overwrites its summary file. Artifact paths reference existing files; they are not copied into a portable bundle.
