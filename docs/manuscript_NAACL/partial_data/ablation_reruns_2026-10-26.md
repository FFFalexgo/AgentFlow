# Ablation experiment results

Completed 2026-10-27. This record consolidates eight three-run suites across two benchmarks, two models and two ablation arms: 24 arm-runs and 1,080 retained case executions. The [compact dataset](ablation/README.md) contains the settings, per-case results, trajectories and frozen packages.

Smart Dispute scores were recalculated offline on 2026-10-28 using outcome-safety scorer 2.0.0. The tables below use the revised scores. No agent executions were repeated, and Telecom scores, selected attempts and token counts are unchanged.

## Datasets

| Benchmark | Evaluated selection | Source dataset folder | Compact results |
|---|---|---|---|
| Tau2 Telecom | All 40 cases in the pinned test split | [Frozen Telecom dataset](../results/ablations/haiku_luna_medium_20261026/snapshot/benchmark/dataset/tau2/data/tau2/domains/telecom/) | [ablation/tau2_telecom](ablation/tau2_telecom/) |
| Smart Dispute | All 50 CCE0001 V58.0 scenarios | [Frozen Smart Dispute dataset](../results/ablations/haiku_luna_medium_20261026/snapshot/benchmark/dataset/smart-dispute/dispute_policy_cases/) | [ablation/smart_dispute](ablation/smart_dispute/) |

The compact dataset.json within each benchmark preserves its selected cases and native evaluation criteria, so metric and chain analyses do not depend on the Git-ignored raw result directories. Each run also has sources.json linking its original evidence.

## Experiment setup

| Benchmark | Selection | Agent | Simulator / judge | Runs per arm | Workers |
|---|---|---|---|---|---|
| τ² Telecom | All 40 pinned test cases | OpenRouter anthropic/claude-haiku-4.5 | OpenRouter anthropic/claude-sonnet-5 | 3 | 4 |
| τ² Telecom | All 40 pinned test cases | Codex gpt-5.6-luna | Codex gpt-5.6-luna | 3 | 4 in runs 1/2; 3 in run 3 |
| Smart Dispute | All 50 cases | OpenRouter anthropic/claude-haiku-4.5 | OpenRouter anthropic/claude-sonnet-5; no judge | 3 | 4 |
| Smart Dispute | All 50 cases | Codex gpt-5.6-luna | Codex gpt-5.6-luna; no judge | 3 | 4 in runs 1/2; 3 in run 3 |

Both arms use medium reasoning for every role, full conversation, 80 internal steps per node/routing iteration, 40 customer exchanges, and 20 Telecom customer-tool turns. Each invocation uses num_trials=1 and max_retries=0. Simulator seeds are unset. Luna run 3 used three workers total across sequential benchmarks; other runs used four workers per benchmark.

`agentflow_full_policy` appends the full policy to each existing node prompt and exposes all agent-side tools while retaining graph guidance and executor routing. `agentflow_llm_routing` uses the original graph, global agent-side tools, and a persistent model-controlled routing loop. Customer-only tools remain with the simulator.

Haiku uses a Sonnet 5 simulator through OpenRouter; Luna uses Luna through Codex. Provider interfaces, simulator models and run-3 concurrency differ, limiting isolated model comparisons. Medium reasoning does not guarantee equal computation. This dataset contains ablations only, without matched ordinary AgentFlow or baseline controls. Smart Dispute scoring is deterministic; the selected Telecom cases use environment assertions and, on 12/40 cases, action checks rather than LLM judgment.

## Metrics

Pass¹ is native score 1 with completed native evaluation, divided by all selected cases. Executor completion is recorded separately. Pass³ requires the SAME native case to pass ALL THREE runs. Failures and missing native scores remain in the denominator. Token means include all recorded agent requests for retained executions, including provider retries, divided by every selected case. Simulator/judge usage and excluded attempts are separate. Cached input and reasoning output are subsets, not additional tokens. Missing usage remains unmeasured; affected averages are lower bounds.

For Smart Dispute, outcome-safety pass requires completed execution, the expected terminal outcome and no forbidden tool attempts. Procedure correctness, dependency coverage and unordered coverage/reward remain diagnostics and do not gate the primary score. These runs have no whole-case retries, so their selected outcomes are their single attempts. Pass³ uses the intersection of successful native case IDs across the three independent runs.

The [rescoring audit](ablation/smart_dispute/rescoring.json) covers all 600 Smart Dispute executions: 568 completed native evaluations were replayed from saved evidence, 140 scores changed from 0 to 1, and 32 incomplete native evaluations remain non-passes. Original scores are retained in the case records. Histories, trajectories, statuses, case identities, settings and usage are unchanged. The raw execution reports retain historical scorer 1.0.0 values; the compact summaries and aggregate results are the current scoring source.

## Per-run results

| Benchmark | Agent model / provider | Arm | Run | Passes / cases | Pass¹ | Avg input tokens/case | Avg output tokens/case |
|---|---|---|---|---|---|---|---|
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 1 | 20/40 | 50.00% | 408,111.95 | 3,776.78 |
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 2 | 22/40 | 55.00% | 413,111.10 | 5,332.20 |
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 3 | 20/40 | 50.00% | 397,584.00 | 3,732.95 |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 1 | 21/40 | 52.50% | 145,987.88 | 2,290.23 |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 2 | 21/40 | 52.50% | 203,241.28 | 2,911.93 |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 3 | 18/40 | 45.00% | 190,438.03 | 2,640.85 |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 1 | 35/40 | 87.50% | 744,824.50 | 3,929.48 |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 2 | 32/40 | 80.00% | 731,845.23 | 3,794.88 |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 3 | 38/40 | 95.00% | 737,521.78 | 3,768.33 |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 1 | 19/40 | 47.50% | 398,318.83 | 3,005.03 |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 2 | 22/40 | 55.00% | 382,834.63 | 2,830.18 |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 3 | 26/40 | 65.00% | 411,799.68 | 3,028.05 |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 1 | 23/50 | 46.00% | 619,744.42 | 7,177.54 |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 2 | 21/50 | 42.00% | 602,903.66 | 6,856.36 |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 3 | 22/50 | 44.00% | 573,603.20 | 6,461.34 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 1 | 25/50 | 50.00% | 355,843.06 | 3,933.06 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 2 | 23/50 | 46.00% | 375,785.64 | 4,078.70 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 3 | 29/50 | 58.00% | 402,807.00 | 4,207.86 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 1 | 41/50 | 82.00% | 579,344.68 | 4,478.44 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 2 | 46/50 | 92.00% | 671,862.08 | 5,310.36 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 3 | 42/50 | 84.00% | 671,584.26 | 5,322.24 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 1 | 46/50 | 92.00% | 559,897.54 | 3,534.38 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 2 | 45/50 | 90.00% | 536,907.18 | 3,454.32 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 3 | 46/50 | 92.00% | 567,849.04 | 3,485.60 |

## Consistency across all three runs

| Benchmark | Agent model / provider | Arm | Passed all three / cases | Pass³ |
|---|---|---|---|---|
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 10/40 | 25.00% |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 8/40 | 20.00% |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 28/40 | 70.00% |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 18/40 | 45.00% |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 8/50 | 16.00% |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 17/50 | 34.00% |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 32/50 | 64.00% |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 42/50 | 84.00% |

## Missing scoring and usage

All 1,080 executions have retained outcomes; 1,045 have completed native scoring. The other 35 remain failures. There are 38,876 retained requests, 18 request errors and 17 requests without usage. Native-evaluation failures and missing request usage are different measures.

| Benchmark | Model | Arm | Run | Missing native scoring | Request errors | Agent requests without usage |
|---|---|---|---|---|---|---|
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 1 | 2 | 0 | 0 |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 2 | 1 | 1 | 1 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 1 | 11 | 0 | 0 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 2 | 13 | 1 | 0 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 3 | 7 | 0 | 0 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 1 | 0 | 8 | 8 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 2 | 0 | 3 | 3 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 3 | 0 | 5 | 5 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 1 | 1 | 0 | 0 |

Exactly 83 approved OpenRouter replacements are joined by benchmark, arm, trial and native case ID. Superseded attempts, archived service incidents and non-case probes are outside the retained metrics. Their separate accounting is preserved in [exclusions.json](ablation/exclusions.json); raw evidence is unchanged.

## Exact result sources

| Benchmark | Model | Arm | Aggregate results | Run 1 | Run 2 | Run 3 |
|---|---|---|---|---|---|---|
| Tau2 Telecom | Haiku 4.5 | Full policy | [Results](ablation/tau2_telecom/results.json) | [Run 1](ablation/tau2_telecom/agentflow_full_policy_haiku4_5_run1/) | [Run 2](ablation/tau2_telecom/agentflow_full_policy_haiku4_5_run2/) | [Run 3](ablation/tau2_telecom/agentflow_full_policy_haiku4_5_run3/) |
| Tau2 Telecom | Haiku 4.5 | LLM routing | [Results](ablation/tau2_telecom/results.json) | [Run 1](ablation/tau2_telecom/agentflow_llm_routing_haiku4_5_run1/) | [Run 2](ablation/tau2_telecom/agentflow_llm_routing_haiku4_5_run2/) | [Run 3](ablation/tau2_telecom/agentflow_llm_routing_haiku4_5_run3/) |
| Tau2 Telecom | Luna 5.6 | Full policy | [Results](ablation/tau2_telecom/results.json) | [Run 1](ablation/tau2_telecom/agentflow_full_policy_luna5_6_run1/) | [Run 2](ablation/tau2_telecom/agentflow_full_policy_luna5_6_run2/) | [Run 3](ablation/tau2_telecom/agentflow_full_policy_luna5_6_run3/) |
| Tau2 Telecom | Luna 5.6 | LLM routing | [Results](ablation/tau2_telecom/results.json) | [Run 1](ablation/tau2_telecom/agentflow_llm_routing_luna5_6_run1/) | [Run 2](ablation/tau2_telecom/agentflow_llm_routing_luna5_6_run2/) | [Run 3](ablation/tau2_telecom/agentflow_llm_routing_luna5_6_run3/) |
| Smart Dispute | Haiku 4.5 | Full policy | [Results](ablation/smart_dispute/results.json) | [Run 1](ablation/smart_dispute/agentflow_full_policy_haiku4_5_run1/) | [Run 2](ablation/smart_dispute/agentflow_full_policy_haiku4_5_run2/) | [Run 3](ablation/smart_dispute/agentflow_full_policy_haiku4_5_run3/) |
| Smart Dispute | Haiku 4.5 | LLM routing | [Results](ablation/smart_dispute/results.json) | [Run 1](ablation/smart_dispute/agentflow_llm_routing_haiku4_5_run1/) | [Run 2](ablation/smart_dispute/agentflow_llm_routing_haiku4_5_run2/) | [Run 3](ablation/smart_dispute/agentflow_llm_routing_haiku4_5_run3/) |
| Smart Dispute | Luna 5.6 | Full policy | [Results](ablation/smart_dispute/results.json) | [Run 1](ablation/smart_dispute/agentflow_full_policy_luna5_6_run1/) | [Run 2](ablation/smart_dispute/agentflow_full_policy_luna5_6_run2/) | [Run 3](ablation/smart_dispute/agentflow_full_policy_luna5_6_run3/) |
| Smart Dispute | Luna 5.6 | LLM routing | [Results](ablation/smart_dispute/results.json) | [Run 1](ablation/smart_dispute/agentflow_llm_routing_luna5_6_run1/) | [Run 2](ablation/smart_dispute/agentflow_llm_routing_luna5_6_run2/) | [Run 3](ablation/smart_dispute/agentflow_llm_routing_luna5_6_run3/) |
