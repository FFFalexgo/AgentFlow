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
| Shared evaluator | Serial execution order, failure outcomes, prepared-case cleanup, aligned report/result sequences | Benchmark-specific scores, environments, model setup |
| AgentFlow | Translation into executor requests, case workspaces, executor/hook construction, artifact references | Benchmark-native answers and scoring |
| BaselineDeepAgent | Direct model/tool loop, attachment messages, emitted conversation history | Policy graphs, executor document tools, native benchmark scoring |
| Shared writer | `result.json`, per-group summary, common persistence fields | Model execution and automatic provenance discovery |

The baseline module has no executor imports. AgentFlow is the evaluator's executor boundary. The package's top-level `__init__` eagerly exports AgentFlow, so importing `evaluator` still loads its executor dependencies; baseline execution itself does not use the executor. Tau2 integration code lives in `benchmark/integrations/tau2` and is imported explicitly by callers.

## Case lifecycle

1. `Benchmark.cases()` yields native cases in the integration's chosen order. Repeated trials are separate cases.
2. The loop obtains `benchmark.task_id(case)`, assigns an execution ID in memory, and calls `prepare_case(case)` to obtain visible inputs, tools, and scoring state.
3. The evaluator constructs a validated `AgentRequest` from those inputs and identities, then calls `await agent.run(request, tools)`.
4. On a successful report, `PreparedCase.evaluate(report)` calculates benchmark-owned scores.
5. A `finally` block closes the prepared case. The loop then proceeds to the next case.
6. The caller receives `BenchmarkRun`, adds any required native identity for failure records, and explicitly invokes the shared writer.

The loop is serial. Although its API is async, current AgentFlow and baseline execution use synchronous model/executor calls internally; it is not a concurrent case scheduler. Each evaluation assigns fresh attempt IDs without allocating files. Direct agent calls must supply distinct execution IDs for separate attempts.

## AgentFlow execution

The constructor loads and validates the graph package and stores the workspace location. Each `run` exclusively creates `<workspace_store_root>/<escaped_task_id>/<execution_id>/` and passes it through the executor's existing `workspace_store_root` argument. The executor creates its normal `<policy_id>/<executor_id>/` subtree there. AgentFlow opens its checkpointer through LangGraph's `SqliteSaver.from_conn_string` context manager. The shared [create_coordinator](../../src/executor/runtime.py) function assembles node/hook executors and their coordinator using that checkpointer; the adapter runs the coordinator and maps its outcome. The checkpoint connection closes on context exit, including errors. The returned report preserves the request's attempt ID and points to workspace, memory, and history artifacts rather than copying executor history into chat messages.

`profile_key` defaults to `"aws"` for both node and hook execution. A nonempty explicit key overrides both. Explicit `None` retains inference from each injected model's `ls_provider`, so separate executor and hook models can infer different keys. The existing fallback also treats an empty key as inference. The key must match the profile lookup used for the model; it does not select a model, obtain credentials, or change providers.

`AgentFlow.run` leaves shared model clients open. `aclose()` invokes their available `close()` methods, once per distinct model object within that call. Async context-manager exit calls `aclose()`. See the [executor architecture](../executor/architecture.md) for graph routing, hook behavior, and workspace internals.

## Baseline conversation and documents

The constructor accepts a model, a caller-supplied system prompt, and a positive `max_steps` budget. Each case gets a fresh `create_deep_agent(..., subagents=[])`. DeepAgent supplies its normal prompt, middleware, and tools in addition to the case tools. There is no AgentFlow graph or node routing.

`stream(..., stream_mode="values")` starts with one user message and executes the full model/tool loop. An AI message can contain an `ask_customer` tool call; the framework executes the callable, appends a tool result linked by its call ID, and invokes the model again with accumulated state. A single `run` can therefore contain many customer exchanges. It normally finishes when the model returns without tool calls. The baseline does not enforce benchmark-specific customer stop conditions.

Request text and documents become the initial user message. Text, JSON, XML, and YAML attachments are decoded as UTF-8; images and other binary files use standard base64 content blocks. Filename labels and binary filename metadata are retained. Attachments are passed in full, not paged through document tools. Provider support and model context limits apply; the baseline does not convert Office documents or PDFs to text.

## Failures and history

| Failure | Shared-loop behavior |
| --- | --- |
| Preparation raises | Create failed report and zero-score `preparation_error`; continue. No prepared case is available to close. |
| Agent raises before returning a report | Create failed report and zero-score `agent_error`; close the case. |
| Agent returns `status="failed"` | Retain its report/history, record zero-score `agent_error`, skip normal scoring, and close the case. |
| Scoring raises | Preserve the agent report and record zero-score `evaluation_error`. |
| Cleanup raises | Add `cleanup_error` diagnostics to the existing outcome without replacing the primary score/error. |

The execution ID is allocated before preparation, so preparation failures retain that same ID and the known task ID. Missing or blank task IDs fail validation before allocation. The integration must provide a native ID or a stable source locator. Requests, reports, and scores must preserve the allocated execution ID; conflicting identities are rejected.

The baseline retains the latest emitted message-state reference and serializes once at success or caught execution failure. A failed report has empty final output and an error diagnostic. It can contain an unanswered tool call. Unfinished model responses and parallel tool results not yet present in an emitted state are not recovered. Input conversion and agent construction occur before this streaming catch; their exceptions are handled by the shared loop and may lack history. This is in-memory failure capture, not process-crash recovery.

## Persistence

`evaluate` performs no filesystem operations. AgentFlow owns workspace creation; a baseline returns its output and history in memory. `save_run_results` merges paired reports and scores into the [shared output format](data-model.md), and `save_summary` can combine summary entries across groups. Case paths use integration-provided source indices and trials, never an agent-maintained counter.

A runner can reserve a directory using `create_eval_run_dir` and configure AgentFlow with `workspace_store_root=output / "cases"` before evaluation. Afterward, `save_run_results` writes case records beside that subtree. Provenance is stored in each record; there is no separate manifest or whole-run serialization. See [run persistence](README.md#saving-results) for the layout.

Saving is synchronous and happens after evaluation in the current runner. Existing case output directories are rejected. Writes are not transactional: a save error can leave earlier cases or a newly created case directory on disk. `save_summary` overwrites its summary file. Artifact paths reference existing files; they are not copied into a portable bundle.
