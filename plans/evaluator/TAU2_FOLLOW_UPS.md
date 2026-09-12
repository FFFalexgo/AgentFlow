# Tau2 follow-ups

Status: deferred as of 2026-09-12. [SOP-Bench](04_SOP_BENCH.md) is the next integration priority. These diagnosed issues remain open; they do not block work on that benchmark.

Evidence: [latest full-run verification](../../benchmark/results/tau2_test/eval_20260912_170816_0001/verification.md), [failure and simulator diagnosis](../../docs/benchmarks/tau2/2026-09-12-simulator-diagnosis.md), and [earlier run/manuscript comparison](../../docs/benchmarks/tau2/2026-09-12-test-run-diagnosis.md). The full rerun has 80 complete terminal evaluations; completion does not mean every task earned reward.

| Issue | Evidence | Bounded follow-up when resumed |
|---|---|---|
| Structured-result compliance | Telecom 333 exhausted three internal attempts without the required result-tool call; eleven invalid-output node errors occurred across telecom. A fresh case retry passed. | Reproduce the missing structured result with a scripted model, then propose a targeted format reminder/recovery. Any executor change requires separate agreement; do not silently accept arbitrary assistant JSON. |
| Troubleshooting order and failure evidence | Telecom 251 hit 80 steps with a VPN still connected; its next attempt disconnected it and passed. Checkpoints were needed because the failed node's exported trajectory was absent. | Review diagnostic sequencing and evidence retained across attempts before increasing limits again. Treat executor history export as a separate change if needed. |
| Payment handoff | Telecom 267 left payment unexecuted before transfer. A diagnostic rerun paid and passed with unchanged code. | Check that customer payment is completed and verified before escalation. A successful retry alone does not close the behavioral issue. |
| Agent escalation and mutation ordering | Retail 32/33/36/77 transferred before alternatives were discussed; 27 returned an order before attempting the preferred exchange. | Review policy/graph behavior for explaining unsupported requests, allowing customer alternatives, and ordering writes. Use public policy and observed conversation, not hidden reference goals. |
| Simulator fidelity | Retail 39 repeatedly invented an unavailable-address story; 49 lost a mandatory preference in one run but passed the diagnostic rerun. | Audit supplied facts and mandatory preferences separately from reward. Compare the same selected cases with fixed settings and retries disabled; do not treat one sample as a model-wide result. |
| Scenario/reference ambiguity | Retail 45/60/74 contain conditional preferences; 64/100 permit choices broader than the fixed reference. Retail 38 differs in cancellation reason. | Document ambiguity against source instructions. Preserve native scores; any alternative acceptance rule is a separately named metric, not a silent scoring fix. |

Use the [existing batch CLI](../../docs/benchmarks/experiments.md) for targeted reruns. Save each experiment in a fresh directory and retain settings, all attempts, native calls/results, and first-attempt versus terminal scores. Change one factor at a time when testing a hypothesis. A complete zero reward is an observed outcome, not an execution failure eligible for automatic retry.

Before another full-split comparison, distinguish agent mistakes, simulator instruction fidelity, exact-reference mismatches, and runtime errors in the report. Report reward and action components with their denominators. Do not use higher reward alone to justify a simulator change, and do not interpret conditional retries as independent trials or Pass³.

This document records deferred work; it does not schedule another run or start implementation.
