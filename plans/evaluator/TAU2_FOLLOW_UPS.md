# Tau2 follow-ups

Revised 2026-09-13. AgentFlow's two full test splits and the recovered baseline have complete native coverage. The shared progress-write failure is an open batch reliability issue; benchmark-specific behavioral diagnoses remain deferred. [SOP-Bench](04_SOP_BENCH.md) has passed AgentFlow development acceptance and has a full batch awaiting verification.

Evidence: [latest full-run verification](../../benchmark/results/tau2_test/eval_20260912_170816_0001/verification.md), [failure and simulator diagnosis](../../docs/benchmarks/tau2/2026-09-12-simulator-diagnosis.md), and [earlier run/manuscript comparison](../../docs/benchmarks/tau2/2026-09-12-test-run-diagnosis.md). The AgentFlow full rerun has 80 complete terminal evaluations; completion does not mean every task earned reward.

**Shared reliability: progress publication**

The [2026-09-13 baseline verification](../../benchmark/results/tau2/eval_20260913_143457_0001/verification.md) records a Windows `PermissionError` replacing `progress.tmp` with `progress.json` from the start-of-job publication path. The batch stopped with 76 fully scored results and four missing evaluations. Saved progress retained four running labels after process exit. The locking process was not identified.

[Recovery](../../benchmark/results/tau2/eval_20260913_143457_0001/recovery.md) used two fresh CLI runs for retail 40/42 and telecom 261/268. It restored coverage without reproducing or repairing the write failure. Original results, progress, and first-attempt summaries remain unchanged. Case retries cannot repair this path: progress/persistence failures are outside the execution/scoring retry handler.

This belongs to shared `src/evaluator/evaluator.py` and affects any registered benchmark. Its relevance to SOP-Bench is a shared dependency; no evidence here establishes it caused that batch's current state.

1. Reproduce the recorded publication failure through the existing evaluator boundary with a deterministic offline check, including the failure before a job has a saved result.
2. Choose the smallest justified handling for transient replacement conflicts. If bounded retry is warranted, retry only the progress write; do not rerun the agent or hide permanent filesystem failures.
3. Verify permanent failure remains visible, previously saved attempts survive, missing jobs are identifiable, and saved running labels cannot be mistaken for confirmed process liveness.
4. Validate the repair using focused existing runner/CLI tests and a controlled batch. Document any remaining limitation. A successful replacement run alone does not close the issue.

Do not add a general resume framework or rewrite historical artifacts to make an interrupted batch appear complete. Runtime implementation is a separate task from this plan revision.

**Baseline evidence now available**

The [recovered baseline summary](../../benchmark/results/tau2/eval_20260913_143457_0001/recovered_summary.json) contains 80 complete native evaluations: retail reward 24/40 (60%) and action reward 18/40 (45%); telecom reward/action 35/40 (87.5%). AgentFlow terminal reward is retail 27/40 (67.5%) and telecom 39/40 (97.5%). The original baseline first-attempt evidence remains 38 scored cases per domain, with four missing evaluations across the batch.

Baseline used a continuous `max_steps=200`; AgentFlow used `node_recursion_limit=80` per node plus internal retries. Native role models match, but policy representation, budgets, runner versions, and unseeded conversations differ. Recovery involved separate selections and run directories. Use the comparison as descriptive evidence; it does not isolate an architecture effect.

**Deferred benchmark-specific work**

| Issue | Evidence | Bounded follow-up when resumed |
|---|---|---|
| Structured-result compliance | Telecom 333 exhausted three internal attempts without the required result-tool call; eleven invalid-output node errors occurred across telecom. A fresh case retry passed. | Reproduce the missing structured result with a scripted model, then propose a targeted format reminder/recovery. Any executor change requires separate agreement; do not silently accept arbitrary assistant JSON. |
| Troubleshooting order and failure evidence | Telecom 251 hit 80 steps with a VPN still connected; its next attempt disconnected it and passed. Checkpoints were needed because the failed node's exported trajectory was absent. | Review diagnostic sequencing and evidence retained across attempts before increasing limits again. Treat executor history export as a separate change if needed. |
| Payment handoff | Telecom 267 left payment unexecuted before transfer. A diagnostic rerun paid and passed with unchanged code. | Check that customer payment is completed and verified before escalation. A successful retry alone does not close the behavioral issue. |
| Agent escalation and mutation ordering | Retail 32/33/36/77 transferred before alternatives were discussed; 27 returned an order before attempting the preferred exchange. | Review policy/graph behavior for explaining unsupported requests, allowing customer alternatives, and ordering writes. Use public policy and observed conversation, not hidden reference goals. |
| Simulator fidelity | Retail 39 repeatedly invented an unavailable-address story; 49 lost a mandatory preference in one run but passed the diagnostic rerun. | Audit supplied facts and mandatory preferences separately from reward. Compare the same selected cases with fixed settings and retries disabled; do not treat one sample as a model-wide result. |
| Scenario/reference ambiguity | Retail 45/60/74 contain conditional preferences; 64/100 permit choices broader than the fixed reference. Retail 38 differs in cancellation reason. | Document ambiguity against source instructions. Preserve native scores; any alternative acceptance rule is a separately named metric, not a silent scoring fix. |
| Baseline incomplete troubleshooting | The baseline verification records missed follow-up repairs on telecom 251/281, missed refueling on 1983/2280, and omitted roaming on 2089. These cases have complete scoring and valid zeros. | Compare the delivered dialogue and available native evidence on matching cases. Separate agent stopping behavior from simulator fidelity and score completeness; retain the observed baseline budget. |

Use the [existing batch CLI](../../docs/evaluator/instructions.md) for targeted reruns. Save each experiment in a fresh directory and retain settings, all attempts, native calls/results, and first-attempt versus terminal scores. Change one factor at a time when testing a hypothesis. A complete zero reward is an observed outcome, not an execution failure eligible for automatic retry.

Before another full-split comparison, resolve the shared progress-write issue and declare task selection, public policy source, model settings, architecture-specific budgets, and trial/retry rules. Distinguish agent mistakes, simulator instruction fidelity, exact-reference mismatches, and runtime errors in the report. Report reward and action components with their denominators. Do not use higher reward alone to justify a simulator change, and do not interpret conditional retries as independent trials or Pass³.

Local evidence links require retained workspace artifacts. This document records proposed shared reliability work and deferred benchmark investigations; it does not schedule another run or start implementation.
