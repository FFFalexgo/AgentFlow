# Ablation experiment results

Completed on 2026-10-26: all 720 authorized case executions across 16 arm-runs are saved and audited. Smart Dispute stopped at 20:15 EDT; Telecom stopped at 20:29 EDT. Both stopped after run 2. No run-3 artifacts were created, and the 30-minute reporting automation was deleted.

## Per-run results

Pass¹ is the fraction of all selected cases with native full success (score 1), including failed executions in the denominator. It does not require executor status `completed`; statuses are reported separately below. Run numbers refer to separate CLI invocations, each containing one trial. Token figures are recorded agent-only averages per selected case, including failed cases and returned usage on retries. Simulator and judge tokens are excluded.

| Benchmark | Agent model / provider | Arm | Run | Passes / cases | Pass¹ | Avg input tokens/case | Avg output tokens/case |
|---|---|---|---|---|---|---|---|
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 1 | 20/40 | 50.00% | 408,111.95 | 3,776.78 |
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 2 | 22/40 | 55.00% | 413,111.10 | 5,332.20 |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 1 | 21/40 | 52.50% | 145,987.88 | 2,290.22 |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 2 | 21/40 | 52.50% | 203,241.27 | 2,911.93 |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 1 | 35/40 | 87.50% | 744,824.50 | 3,929.47 |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 2 | 32/40 | 80.00% | 731,845.22 | 3,794.88 |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 1 | 19/40 | 47.50% | 398,318.83 | 3,005.03 |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 2 | 22/40 | 55.00% | 382,834.62 | 2,830.18 |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 1 | 6/50 | 12.00% | 619,744.42 | 7,177.54 |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 2 | 6/50 | 12.00% | 602,903.66 | 6,856.36 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 1 | 15/50 | 30.00% | 355,843.06 | 3,933.06 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 2 | 14/50 | 28.00% | 375,785.64 | 4,078.70 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 1 | 41/50 | 82.00% | 579,344.68 | 4,478.44 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 2 | 46/50 | 92.00% | 671,862.08 | 5,310.36 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 1 | 25/50 | 50.00% | 559,897.54 | 3,534.38 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 2 | 24/50 | 48.00% | 536,907.18 | 3,454.32 |

**Pass³ is unavailable.** The user cancelled the third run; no three-run estimate or replacement metric is reported.

## Execution and measurement limitations

All 720 cases have saved results. Native evaluation completed for 692; 28 routing executions ended with agent exceptions before native evaluation completed and are counted as failures. The following table distinguishes these from ordinary incorrect outcomes, blocked execution, step limits, and review-required outcomes.

| Benchmark | Model | Arm | Run | Execution statuses | Native scoring unavailable | Agent requests without usage |
|---|---|---|---|---|---|---|
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 1 | 27 completed; 13 needs_review | 0 | 0 |
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 2 | 28 completed; 12 needs_review | 0 | 0 |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 1 | 4 blocked; 34 completed; 2 failed | 2 | 0 |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 2 | 2 blocked; 36 completed; 2 max_steps | 0 | 0 |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 1 | 1 blocked; 39 completed | 0 | 0 |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 2 | 2 blocked; 38 completed | 0 | 0 |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 1 | 33 completed; 7 max_steps | 0 | 0 |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 2 | 33 completed; 1 failed; 6 max_steps | 1 | 1 |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 1 | 49 completed; 1 needs_review | 0 | 0 |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 2 | 47 completed; 3 needs_review | 0 | 0 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 1 | 7 blocked; 32 completed; 11 failed | 11 | 0 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 2 | 6 blocked; 31 completed; 13 failed | 13 | 0 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 1 | 42 completed; 8 needs_review | 0 | 8 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 2 | 47 completed; 3 needs_review | 0 | 3 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 1 | 49 completed; 1 failed | 1 | 0 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 2 | 2 blocked; 47 completed; 1 max_steps | 0 | 0 |

Native success and executor completion differ in three full-policy cases: one Telecom Luna run-1 result and two Telecom Haiku run-2 results have score 1 with a non-completed executor status. They are included in pass¹ under the stated native-score definition. Native Telecom step-limit outcomes retain the benchmark's recorded zero-score treatment even when individual reward components are null; native scoring code was unchanged.

The audit matched 25,784 started requests to exactly one response/error event each across all roles. There were 13 request errors. Usage was not recorded for twelve failed Codex agent requests: Smart Dispute full-policy runs 1 and 2 have eight and three respectively, and Telecom LLM-routing run 2 has one. The Codex adapter could discard returned usage when rejecting a response, so these records do not establish that the provider omitted usage. Those token totals are incomplete and should be treated as recorded lower bounds. The remaining request error was OpenRouter in Smart Dispute Haiku routing run 2 and returned usage, which is included. Cached-input and reasoning-output subsets are not added again to the reported token totals.

The 28 unavailable native evaluations comprise 24 Smart Dispute Haiku routing failures (21 invalid node selections and three structured-output validation failures), one Smart Dispute Luna routing structured-output failure, two Telecom Haiku routing structured-output failures, and one Telecom Luna routing Codex response failure. No scored failure was selectively rerun.

OpenRouter used its existing routing defaults. Recorded Haiku agent responses came through Amazon Bedrock except for one response through Anthropic in Smart Dispute run 2; the route was not pinned. Sonnet 5 simulated customers for Haiku, while Luna simulated customers for Codex. Cross-provider differences therefore include simulator and provider differences. These runs contain the two ablation arms only; they do not supply a matched ordinary-AgentFlow or baseline control on these models. With two runs, uncertainty and repeatability remain limited.

## Verification and evidence

The [final validation](../results/ablations/haiku_luna_medium_20261026/final_validation.json) checked full frozen dataset coverage, matching native case identities across all models/arms/runs, 720 unique execution IDs and result files, one attempt per case, exact summary/result agreement, requested settings, request-event uniqueness and completion, independently recomputed role-specific token sums, and absence of run-3 artifacts. The [audit script](../results/ablations/haiku_luna_medium_20261026/validate_final.py), [report JSON](../results/ablations/haiku_luna_medium_20261026/report.json), per-batch settings, progress, saved results, and request logs retain the evidence. Raw artifacts are Git-ignored and require the originating results directory when following these links on another machine.

## Setup and provenance

Requested on 2026-10-26. This suite replaces the withdrawn Telecom ablation results. The old result directories and generated packages are archived under `.tmp/withdrawn_ablations_20261026`; their scores are excluded from the retained results. Original source graphs remain unchanged.

| Benchmark | Selection | Agent provider and model | Simulator / judge | Arms | Runs | Workers per benchmark queue |
|---|---|---|---|---|---|---|
| τ² Telecom | All 40 pinned test cases | OpenRouter, `anthropic/claude-haiku-4.5` | OpenRouter, `anthropic/claude-sonnet-5` | `agentflow_full_policy`, `agentflow_llm_routing` | 2 per arm | 4 |
| τ² Telecom | All 40 pinned test cases | Codex, `gpt-5.6-luna` | Codex, `gpt-5.6-luna` | Both arms | 2 per arm | 4 |
| Smart Dispute | All 50 current cases | OpenRouter, `anthropic/claude-haiku-4.5` | OpenRouter, `anthropic/claude-sonnet-5`; no judge | Both arms | 2 per arm | 4 |
| Smart Dispute | All 50 current cases | Codex, `gpt-5.6-luna` | Codex, `gpt-5.6-luna`; no judge | Both arms | 2 per arm | 4 |

All roles use medium reasoning. The user reduced the scope on 2026-10-26 to stop after run 2 for both benchmarks and both models. There are now eight benchmark/model/run combinations containing both arms: 16 arm-runs and 720 case executions. Run 3 is cancelled. Each benchmark has a sequential queue with four case workers; the two queues may run concurrently, giving eight case workers total. Each CLI invocation uses `num_trials=1` and `max_retries=0`, making the two runs independent and avoiding selective whole-case retries. Provider retries and graph node-attempt budgets remain unchanged. Other settings remain full conversation, JSON memory, 80 internal steps per node/routing iteration, 200 baseline steps (inactive for these arms), 40 customer exchanges, and 20 Telecom customer-tool turns. The simulator seed remains unset, as in the previous runs.

Full policy appends the complete policy and exposes global agent tools while preserving the graph executor. LLM routing uses the original graph, global agent tools, and the previously implemented persistent model-controlled routing loop. Neither benchmark graph nor the executor/schema is changed for this rerun. Haiku uses the existing OpenRouter routing defaults; no Gemma-specific route or tool-choice override is applied.

The original three-run plan is preserved as `original_three_run_plan.json`. The active plan sets `max_trial=2`; the queue controllers were replaced while preserving the active evaluator processes, and the CLI launcher rejects run 3 before opening model clients. An offline check verified that resuming waits for the existing evaluator, launches the remaining run-2 batch only once, and never schedules run 3.

The [suite plan](../results/ablations/haiku_luna_medium_20261026/plan.json) saves all CLI overrides. A shared source snapshot and dependency listing accompany it. The launcher invokes the existing evaluator CLI and observes provider requests without changing prompts, tool choice, models, scoring, or retry behavior. No new TOML configuration is introduced.

The [generated results table](../results/ablations/haiku_luna_medium_20261026/report.md) and [machine-readable report](../results/ablations/haiku_luna_medium_20261026/report.json) contain pass¹ and average agent input/output tokens per case for each of runs 1 and 2. Pass³ is unavailable because the third run was cancelled; it will not be inferred from two runs. Failed cases stay in the denominator; incomplete native scoring is reported separately. Token totals include recorded usage on provider retries and failed requests when available, exclude simulator/judge usage, and do not double-count cached/reasoning subsets. Requests without recorded usage are explicitly counted as unmeasured. The suites use different simulator models across providers, so cross-provider differences are not an agent-model-only comparison.

Both queues started at 16:40 EDT on 2026-10-26. Initial live responses were verified for Telecom through Codex Luna and Smart Dispute through OpenRouter Haiku, with medium reasoning and separate agent/simulator usage. An initial launcher import error was corrected before any model requests; its startup logs are archived separately. Offline checks verified all 12 CLI selections, source-snapshot equality, role-separated token accounting, failed-case denominators, and the all-three intersection calculation.
