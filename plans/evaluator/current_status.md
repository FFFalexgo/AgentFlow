# Evaluator Current Status

Status: implementation and evidence snapshot updated on 2026-09-12. This document replaces plans 01–03. Both 40-task Tau2 test splits completed live evaluation; seven subsequent diagnostic executions exercised the new batch CLI. Those seven cases validate that command's live path, not another full-split performance estimate.

The shared evaluator and results writer are implemented. Tau2 is the only implemented benchmark integration. SOP-Bench and Smart Dispute source packages and integrations are not present in the inspected workspace.

## Ownership and package layout

| Location | Current responsibility |
|---|---|
| [src/evaluator](../../src/evaluator/) | Shared contracts, serial lifecycle, tools, AgentFlow and baseline agents, model setup, and results persistence |
| [src/evaluator/tools.py](../../src/evaluator/tools.py) | Tool definitions/conversion and optional case-owned execution/recording |
| [src/evaluator/interaction.py](../../src/evaluator/interaction.py) | Optional model conversation support |
| [benchmark/integrations/tau2](../../benchmark/integrations/tau2/) | Native task selection, case state, tool discovery and execution, customer simulation, trajectory, and reward adaptation |
| [benchmark/dataset/tau2](../../benchmark/dataset/tau2/) | Required native domain source and benchmark data |
| [benchmark/experiments.py](../../benchmark/experiments.py) | Shared experiment runner and TOML/CLI entry point; owns concurrency, fresh retries, progress, agent selection, and persistence |
| [benchmark/integrations/tau2/experiments.py](../../benchmark/integrations/tau2/experiments.py) | Tau2 selection flags, native task validation, judge preflight, policy loading, and provenance |
| [docs/evaluator](../../docs/evaluator/) | Shared package documentation |
| [docs/benchmarks/tau2](../../docs/benchmarks/tau2/) | Tau2 usage, source adaptations, and recorded acceptance outcomes |

The evaluator imports no benchmark integration. AgentFlow uses public executor APIs; benchmark state and private grading inputs remain outside the executor.

## Shared contracts and lifecycle

The public entry point is `await benchmark.evaluate(agent)`. [contracts.py](../../src/evaluator/contracts.py) defines the following boundaries:

| Contract | Implemented behavior |
|---|---|
| `AgentRequest` | Attempt `execution_id`, source `task_id`, visible text, optional document bytes, and a callback supplying current public conversation |
| `AgentReport` | Matching execution ID, agent status, optional output/history, artifact references, and diagnostics |
| `BenchmarkResult` | Matching execution ID, native identifiers, score, native components, terminal reason, and diagnostics |
| `BenchmarkRun` | Aligned report and result tuples in case order |
| `Agent.run(request, tools)` | Async execution against the prepared case's callable tools |
| `Benchmark.cases/task_id/prepare_case` | Required hooks for native case enumeration, source identity, and case construction |
| `Benchmark.native_ids(case)` | Optional JSON identifiers captured before preparation and retained on failures; no numeric index or trial required |
| `PreparedCase` | Owns visible inputs and bound tools; implements scoring, with optional `open` and `close` hooks |
| `Benchmark.finalize_result` | Optional attachment of benchmark diagnostics before cleanup, including ordinary failure outcomes |

The [shared loop](../../src/evaluator/evaluate.py) runs cases serially:

1. Read the source identity and optional native identifiers, then allocate a fresh execution ID.
2. Call `prepare_case`, take ownership of the returned case, and call `open`.
3. Build the request from the case's visible inputs and invoke the supplied agent with its tools.
4. Score a valid report unless its status is `failed`; that status produces the shared agent-error result.
5. Preserve captured identity, call `finalize_result` once, and close the returned case once.

Ordinary preparation, opening, agent, and scoring exceptions become correlated failure records. Automatically captured errors contain phase and exception type, without raw exception text. Finalization and cleanup errors are secondary diagnostics and preserve the primary outcome. A finalizer must preserve execution and native identity; it does not retry execution or scoring.

Opening can perform initialization that needs cleanup even if it fails. Resources allocated before `prepare_case` returns remain that method's responsibility. Cancellation and other interruptions propagate after cleanup without returning a partial run. Case enumeration and identity-hook errors propagate before the per-case lifecycle begins.

These hooks remove the need for integrations to override the evaluation loop, maintain a separate attempt registry, or repair failure identity after a run.

## Tools, agents, and model setup

[EvaluatorTool](../../src/evaluator/tools.py) carries a name, description, bound callable, and optional Pydantic argument schema. `index_tools` validates types and duplicate names while preserving order and the original bound objects. `PreparedCase` uses it when accepting tools. `build_base_tool(s)` converts those tools to LangChain tools.

The shared tool conversion functions do not discover domain methods or execute calls. Optional `ToolSession` in `evaluator.tools` indexes role-specific tools, validates arguments, serializes execution, and records calls/results for a case. `ModelConversation` in `evaluator.interaction` supplies a bounded model/tool response loop using that session. Benchmarks retain domain discovery, state, synchronization, prompts, terminal rules, and scoring; existing lifecycle contracts are unchanged.

[AgentFlow](../../src/evaluator/agentflow.py) accepts either a graph package path or an already-loaded `PolicyGraph`, plus a supplied model. It supplies request text and either full public conversation or the latest user message at each node attempt, runs the existing executor, and returns workspace artifact references. [BaselineDeepAgent](../../src/evaluator/baseline.py) uses the same request/tool boundary with a fresh model conversation and returns visible history and final output. It always receives the full initial public dialogue and retains later messages within its single loop; it has no conversation-selection option.

[ModelProvider](../../src/evaluator/providers.py) is an optional shared convenience for Codex, AWS, and OpenRouter. It reads existing [agent configuration](../../config/agents.toml), supports requested roles and model overrides, and exposes non-secret resolved provenance. Each `open()` scope creates and closes its model clients. Benchmark integrations accept models from callers and do not select providers or close caller-owned clients.

There is no requirement that every benchmark use a simulator or judge. Callers request only the roles their benchmark needs.

## Persistence

[results.py](../../src/evaluator/results.py) provides `create_eval_run_dir`, `save_run_results`, and `save_summary`. Evaluation itself does not write results; the caller explicitly saves the returned run with provenance.

- `create_eval_run_dir` allocates a new run directory with a `cases/` subtree that can also hold AgentFlow workspaces.
- `save_run_results` validates report/result pairing and writes one `result.json` per case plus a summary list. It preserves native scores rather than recalculating them.
- Optional nonnegative `index` and `trial` values retain the indexed task/trial layout. Cases without an index use their escaped execution ID for the directory; absent index/trial values remain null in saved records.
- Output comes from `AgentReport.read_output()`, which can fall back to the memory artifact. History comes from inline history or the referenced history file. Artifact references are retained without copying their files.
- The writer does not discover provenance, redact arbitrary reports, or aggregate benchmark scores. Writes are incremental; a persistence failure can leave earlier records on disk.

Saved output or workspace memory is not automatically a benchmark's customer-facing transcript. Each integration must identify the actual evidence required by its native scorer.

## Tau2 implementation

Tau2 currently supports retail and telecom, with native reward as its sole scoring path. [Tau2Config and Tau2Benchmark](../../benchmark/integrations/tau2/provider.py) select tasks, splits, trials, and customer limits and accept caller-supplied simulator and judge models.

The integration directly imports the required Tau2 source under `benchmark/dataset/tau2/src`; [tools.py](../../benchmark/integrations/tau2/tools.py) resolves that source root and supports `TAU2_SOURCE_ROOT`. Native domain models, business tool implementations, toolkit markers, and required helpers are reused. There is no `_vendor` directory. Tau2's Environment classes, runner, orchestrator, simulator runtime, and voice stack are not used for execution.

Each prepared case loads fresh domain databases and applies private task setup. A domain/role class mapping selects the native tool objects; marked methods are discovered automatically. The agent receives domain tools and `ask_customer`. Telecom device tools belong to the customer simulator.

`Tau2PreparedCase` owns a shared `ToolSession` for both agent and customer calls. Its native tool wrapper translates business errors and synchronizes state; its availability callback enforces customer stops/limits. Shared code owns argument validation, call IDs, serial execution, and recorded results/errors. [UserSimulator](../../benchmark/integrations/tau2/usersim.py) supplies native prompts, roles, and stop markers to the shared `ModelConversation` loop.

Telecom synchronization uses the extracted native [sync_telecom](../../benchmark/dataset/tau2/src/tau2/domains/telecom/sync.py) function over agent/customer tool objects. It keeps account and device state consistent after setup and tool calls without constructing a TelecomEnvironment.

For state scoring, the case reads actual final databases directly and privately initializes separate reference databases, then applies reference actions. It does not replay the completed agent run or restore checkpoints. [scoring.py](../../benchmark/integrations/tau2/scoring.py) receives serialized state, assertion outcomes, and trajectory and adapts the native DB, environment-assertion, action, communication, and NL reward rules. Required NL checks use the supplied judge; incomplete evaluation remains distinguishable from a valid zero reward.

Tau2 uses `native_ids` and `finalize_result` for identity and available diagnostics on success and failure. It inherits the shared evaluation loop. Native task fields, trajectories, component semantics, and reference state remain benchmark-owned.

## Evidence and remaining work

Offline coverage is under [tests/evaluator](../../tests/evaluator/), [Tau2 tests](../../benchmark/integrations/tau2/tests/), and [shared batch tests](../../benchmark/test_experiments.py). It covers native state and scoring, lifecycle failures, model ownership, global worker limits, fresh retries, retained attempts, and CLI selection without model calls. All 220 relevant offline tests passed on 2026-09-12, and the standard 80-task configuration passed CLI dry-run validation.

The [latest full-run verification](../../benchmark/results/tau2_test/eval_20260912_170816_0001/verification.md) records 80 complete terminal evaluations from 81 attempts: telecom reward 39/40 (97.5%), retail reward 27/40 (67.5%), and retail action reward 22/40 (55%). All 1,082 native domain calls have matching results. Agent/judge used OpenRouter Luna, the simulator used Sonnet 5, and customer/node limits were 40/80. Relative to the preceding run, both simulator and limits changed; the result does not isolate either effect. First-attempt and terminal scores remain separate, and retries are not independent trials.

The [diagnosis and seven CLI reruns](../../docs/benchmarks/tau2/2026-09-12-simulator-diagnosis.md) distinguish structured-output failures, inefficient troubleshooting, early escalation, simulator drift, and scenario/reference ambiguity. All seven diagnostic executions completed scoring, with 60 paired domain calls and no node errors. They do not establish that the remaining behavioral issues are fixed.

The shared evaluator loop remains serial. The [batch runner](../../docs/benchmarks/experiments.md) uses one worker pool across groups, with private models, state, conversations, and workspaces per attempt. Failed executions/evaluations can be retried; a complete zero reward is not retried. All attempts, first-attempt summaries, terminal summaries, and progress are saved. Retry-enabled jobs contain one case. No checkpoint/resume or actual-run state replay is added.

The Python `run()` API is benchmark-independent. The CLI currently selects only Tau2 and still reads its domain/task settings and diagnostic metric names; adding SOP-Bench must make those CLI choices integration-specific. Native selection and judge checks stay in the integration. Neither the shared evaluator nor the Python runner imports benchmark implementations.

Use the checked-in [Tau2 batch configuration](../../benchmark/configs/tau2_test.toml) and shared command for further runs. Six obsolete batch/progress scripts were removed from the two completed test runs and the stopped full-split run. Results, settings, logs, checkpoints, histories, and the offline verification script were retained. Local result artifacts remain outside version control; their linked paths require the retained workspace data.

Plan [04: SOP-Bench](04_SOP_BENCH.md) is the next priority. Its first deliverable is a verified mapping to actual native components, which are absent locally. [Tau2 follow-ups](TAU2_FOLLOW_UPS.md) are tracked separately and do not block that integration. Plan [05: Smart Dispute](05_SMART_DISPUTE.md) remains pending access to its own native components. New integrations should implement only missing benchmark behavior and reuse the existing lifecycle, model setup, tools, batch runner, and persistence.
