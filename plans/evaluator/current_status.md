# Evaluator Current Status

Revised 2026-09-13 from current source, existing offline tests, CLI dry runs, and retained local result artifacts. This is a working-tree snapshot, including new files that have not all been staged; it does not certify reproduction from a fresh checkout. It replaces plans 01–03. Current API references are the [case contracts](../../docs/evaluator/data-model.md) and [Evaluator/CLI instructions](../../docs/evaluator/instructions.md).

The shared evaluator and two native integrations are implemented. Tau2 has complete AgentFlow results and complete baseline coverage after recovery. SOP-Bench referral-abuse v2 has passed one-case AgentFlow acceptance; its newly launched full batch has no verified terminal result. Smart Dispute has no implementation or native source in the inspected integration tree.

**Implemented ownership**

| Component | Current responsibility |
|---|---|
| [contracts.py](../../src/evaluator/contracts.py), [evaluate.py](../../src/evaluator/evaluate.py) | Typed request/report/result boundaries, source identity, serial prepared-case lifecycle, failure correlation, finalization, and cleanup |
| [tools.py](../../src/evaluator/tools.py), [interaction.py](../../src/evaluator/interaction.py) | Tool conversion, optional case-owned ToolSession execution/recording, and bounded ModelConversation interaction |
| [agentflow.py](../../src/evaluator/agentflow.py), [baseline.py](../../src/evaluator/baseline.py) | AgentFlow through public executor APIs and BaselineDeepAgent through the same request/tool contract |
| [providers.py](../../src/evaluator/providers.py) | Caller-selected Codex, AWS, or OpenRouter models, declared roles, non-secret provenance, and client cleanup |
| [results.py](../../src/evaluator/results.py) | Explicit result persistence for direct callers; shared case records and summaries used by batch execution |
| [evaluator.py](../../src/evaluator/evaluator.py) | EvaluatorConfig, EvaluationGroup, validation, graph/model setup, workers, fresh retries, progress snapshots, and attempt persistence |
| [cli.py](../../src/evaluator/cli.py), [registry.py](../../src/evaluator/registry.py) | TOML plus overrides, selected-class loading, dry runs, saved status, and console reporting |
| [benchmark registrations](../../benchmark/configs/benchmarks.toml) | User-owned names mapped to importable Evaluator subclasses |
| [Tau2 integration](../../benchmark/integrations/tau2/) | Native retail/telecom task preparation, tools, customer simulation, state synchronization, and native reward adaptation |
| [SOP-Bench integration](../../benchmark/integrations/sop_bench/) | Referral-abuse v2 row selection, native tool manager/parser, private labels, decision extraction, and scoring |

Importing the evaluator does not load native integrations. Registry loading validates class paths; only the selected registration imports benchmark code. The deleted `benchmark/experiments.py` and native parser-hook approach are not extension points.

**Two execution levels**

`await benchmark.evaluate(agent)` is the serial case API. The shared loop captures `task_id` and optional `native_ids`, allocates an `execution_id`, prepares and opens the case, invokes the agent, scores an eligible report, finalizes once, and closes once. A report with status `failed` skips native scoring. Ordinary preparation, opening, agent, and scoring failures become correlated records; finalization/cleanup errors remain secondary diagnostics. Cancellation propagates after cleanup. Enumeration and identity failures occur before the case lifecycle. See [contracts and failure behavior](../../docs/evaluator/data-model.md).

`Evaluator.validate()` and `Evaluator.run()` are the batch API. A native subclass declares `config_type`, `model_roles`, and optional `metrics`, supplies ordered `EvaluationGroup` values through `prepare()`, and optionally implements `preflight()`. Preparation and validation do not call models or write artifacts. Preflight runs after output initialization. The base loads AgentFlow packages from `graph_root/<group>/package` and gives the baseline its group's public policy prompt.

One worker pool covers all architectures and groups. Each scheduled task has fresh attempt-owned models, benchmark state, conversation, and workspace. Trials within a job run serially. Retries require `num_trials=1` and one case per construction function; independent trials require `max_retries=0`. Execution/scoring failures can trigger fresh retries, but valid completed zero rewards cannot. Persistence failures propagate instead of becoming automatic case retries. There is no in-place resume or replay of actual-run state.

Direct batch calls are silent. The CLI reads saved progress and prints completed attempts and periodic summaries; `--progress-interval` is a CLI option, not a TOML setting. `--set KEY=TOML` handles common and native settings. See [current instructions](../../docs/evaluator/instructions.md).

**Models, agents, and artifacts**

Integrations consume caller-supplied models and do not close caller-owned clients. The batch base uses `ModelProvider` to create and close the declared roles per attempt. Tau2 declares agent/simulator/judge; SOP-Bench declares only agent.

AgentFlow refreshes public conversation per node attempt using `full` or `latest` selection and returns executor artifact references. BaselineDeepAgent receives the full initial public dialogue and retains later exchanges in its continuous loop. Baseline `max_steps` and AgentFlow `node_recursion_limit` have different meanings; an 80-step per-node budget is not equivalent to an 80-step baseline run.

The batch saves `run_settings.json`, `progress.json`, `first_attempt_summary.json`, terminal `summary.json`, and architecture/group/job/attempt records. Construction or preflight failures can have separate failure files without ordinary result records. Summary length alone is insufficient to establish coverage.

The shared writer preserves native scores, output/history, identifiers, diagnostics, and artifact references. Numeric indices/trials are optional. It does not redact arbitrary native content, calculate benchmark aggregate metrics, copy referenced artifacts into a portable bundle, or make all writes transactional. `AgentReport.read_output()` can fall back to memory, but native scorers must choose evidence explicitly: Tau2 scores delivered communication; SOP-Bench uses explicit output or the final completed node summary, never workspace memory.

**Native benchmark boundaries**

| Benchmark | Implemented behavior | Important limit |
|---|---|---|
| Tau2 retail/telecom | Reuses required native source/data and tool methods; case-owned ToolSession and ModelConversation; separate agent/customer state; native telecom synchronization; native DB, assertion, action, communication, and NL reward semantics | Native runner, orchestrator, Environment classes, and simulator runtime are not used. Reference databases are private and separate. Unsupported simulator seeds remain null. Other domains and live AWS acceptance are unverified. |
| SOP-Bench referral-abuse v2 | All 200 source rows, original row IDs, private decision labels, six native tools, native parser/fuzzy comparator, and migrated six-node graph package | Additional SOP datasets are unsupported. Tool accuracy measures successful calls, not policy compliance. AgentFlow's final decision must be in its last completed node summary. |
| Smart Dispute | Existing contracts provide the intended integration path | Native components, actual APIs, permitted inputs/models, and output storage are still required. |

Source inventory and adaptations belong in the [dataset catalog](../../benchmark/dataset/catalog.md), [Tau2 guide](../../docs/benchmarks/tau2/README.md), and [SOP-Bench guide](../../docs/benchmarks/sop_bench/README.md). SOP-Bench retains native tool bodies/data and decision comparison, adapts parser logging, and restores the source rehabilitation enum `None` after pandas parsing. No second policy implementation is used as its scorer.

**Verification on 2026-09-13**

The existing evaluator, Tau2, and SOP-Bench offline suites passed: **236 tests in 36.57 seconds**. This supersedes earlier cumulative test-count notes; changing suite composition means those counts are not a quality trend.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evaluator benchmark/integrations/tau2/tests benchmark/integrations/sop_bench/tests -q --show-capture=no
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau2.toml --dry-run
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/sop_bench.toml --dry-run
```

Both native configuration dry runs passed without model calls. SOP-Bench selected source row 0, one worker, and no retries. Tau2 selected its retail/telecom test configuration. The suites cover lifecycle failures, model ownership, native execution/scoring, tool evidence, selection, persistence, worker limits, fresh retries, and CLI registration. Passing tests did not reproduce or resolve the observed Windows progress-write failure.

The SOP-Bench guide also records an earlier offline sweep of six tools across 200 rows: 1,200 serializable calls without errors. That is recorded tool/data compatibility evidence, not agent performance or a sweep rerun for this revision.

**Live evidence**

| Evidence | Verified or recorded outcome | Interpretation |
|---|---|---|
| [Tau2 AgentFlow full-split verification](../../benchmark/results/tau2_test/eval_20260912_170816_0001/verification.md) | 80 complete terminal evaluations from 81 attempts; retail native reward 27/40 and action reward 22/40; telecom native/action reward 39/40; 1,082 paired native calls | First native scores were retail 27/40 and telecom 38/40. A fresh retry recovered telecom 333. Simulator and limits changed together relative to the prior run. |
| [Tau2 baseline original verification](../../benchmark/results/tau2/eval_20260913_143457_0001/verification.md) | Interrupted with 76 complete evaluations and four missing outcomes; native reward retail 23/38, telecom 33/38 | These means describe scored cases only. Four stale running entries were missing evaluations, not valid zeros. |
| [Tau2 baseline recovery](../../benchmark/results/tau2/eval_20260913_143457_0001/recovery.md) and [recovered summary](../../benchmark/results/tau2/eval_20260913_143457_0001/recovered_summary.json) | Two fresh runs filled retail 40/42 and telecom 261/268. Recovered coverage is 80/80; retail native reward 24/40 and action reward 18/40; telecom native/action reward 35/40 | Original summaries and interrupted progress are unchanged. Recovery is a separate aggregation and does not retroactively complete original first-attempt evidence. |
| [SOP-Bench development acceptance](../../benchmark/results/sop_bench/eval_20260913_012221_0001/summary.json) | Source row 0 completed, native score 1, parsed decision `account closure`, five successful paired native calls, and saved workspace/history | One development case validates the live AgentFlow path. Earlier two failed development launches remain available; this is not a performance estimate. |
| [SOP-Bench full-batch progress](../../benchmark/results/sop_bench/eval_20260913_171801_0001/progress.json) and [settings](../../benchmark/results/sop_bench/eval_20260913_171801_0001/run_settings.json) | Selected 200 rows, AgentFlow, five workers, one trial, two fresh retries, OpenRouter Luna, and node limit 80. Last inspected saved update: 2026-09-13 17:23:19 UTC, phase `running`, no terminal summary | Launch is established; completion and current process liveness are unverified. Stale progress labels do not establish that jobs are still executing. |

The recovered baseline summary was rechecked for 40 unique tasks per domain, native evaluation completeness, aggregate scores, and existence of its referenced result files. SOP-Bench acceptance was rechecked against its saved record, five unique paired call IDs, and existing workspace/memory/history artifacts. The full historical Tau2 trajectory audits were not rerun for this revision.

Both Tau2 architectures used OpenRouter Luna for agent/judge and Sonnet 5 for the simulator. Baseline used a continuous 200-step limit; AgentFlow used an 80-step per-node limit with internal retries. Baseline recovery used a later CLI and separate run directories. Unseeded conversations, different policy representations/budgets, and recovery prevent attributing the observed score gap to architecture alone. The [seven earlier diagnostic executions](../../docs/benchmarks/tau2/2026-09-12-simulator-diagnosis.md) remain targeted diagnostic evidence, not a new full-split estimate.

Local run artifacts are outside version control and these links require retained workspace data. Some benchmark guides still say SOP-Bench live acceptance is pending; the dated saved acceptance record above supersedes that status claim. Updating durable benchmark evidence notes is part of the remaining evidence review.

**Remaining work**

1. Resolve the terminal state and evidence completeness of the launched SOP-Bench batch; audit all planned cases, attempts, native decisions, call/result pairs, and failures before reporting a 200-row score.
2. Investigate the shared Windows `progress.tmp` replacement failure recorded in the baseline verification. Recovery succeeded without a fix. Keep the proposed repair narrow and preserve explicit failure reporting; see [follow-ups](TAU2_FOLLOW_UPS.md).
3. Complete SOP-Bench baseline acceptance and a defined comparison protocol before broader comparative claims. Preserve the native fuzzy decision metric and use total successful calls divided by total calls for aggregate tool accuracy.
4. Resume the diagnosed Tau2 agent, simulator, and reference issues with focused hypotheses and controlled settings.
5. Implement Smart Dispute only after its native dependencies are known, using both the existing case contract and registered Evaluator subclass.
6. Include the new integration, configuration, tests, and required native files in the eventual delivered change; a locally available or allowlisted file is not necessarily tracked.

The [plan index](README.md) sets the sequence. No further shared framework, per-benchmark scheduling loop, state replay, or new persistence format is required by the current integrations.
