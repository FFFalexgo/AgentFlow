# Retained benchmark experiments

Updated 2026-10-26 from the retained experiment reports and saved case results. This consolidates seven complete three-run suites, the original Retail AgentFlow single run, and the historical Paystub evaluation. Invalid integration runs and debugging subsets are excluded from the result tables. Model and execution failures remain in each valid experiment's denominator.

## Three-run suites

All seven suites use `google/gemma-4-26b-a4b-it` through OpenRouter, high reasoning, automatic tool choice, and four workers. Cloudflare and Google Vertex are distinct agent-provider routes with fallback disabled. Each suite contains three separate runs with `num_trials=1`, using the same cases. Telecom and Retail use all 40 pinned test cases; Smart Dispute uses all 50 current cases; Referral Abuse uses all 200 cases in `referral_abuse_detection_v2`.

| Suite and source | Benchmark | Arm | Agent route | Cases × runs | Final successes, runs 1 / 2 / 3 | First-attempt mean | Final mean | Final all-three success |
|---|---|---|---|---|---|---|---|---|
| [SD-AF, Oct 22](../results/smart_dispute/gemma26b_cf_auto_high_4w_retry2_60s_repeat2_20261022_154223/three_run_comparison.json) | Smart Dispute | AgentFlow | Cloudflare | 50 × 3 | 50 / 47 / 50 | 96.67% | 98.00% | 47/50 = 94.00% |
| [SOP-AF, Oct 22–23](../results/sop_bench/gemma26b_cf_auto_high_3x_20261022/analysis.json) | Referral Abuse | AgentFlow | Cloudflare | 200 × 3 | 197 / 196 / 195 | 97.50% | 98.00% | 189/200 = 94.50% |
| [RETAIL-AF, Oct 23](../results/tau2_retail/gemma26b_cf_auto_high_4w_retry2_60s_20261023_123932/analysis.json) | τ² Retail | AgentFlow | Cloudflare | 40 × 3 | 31 / 31 / 35 | 78.33% | 80.83% | 28/40 = 70.00% |
| [TELECOM-AF, Oct 23](../results/tau2_telecom/gemma26b_cf_auto_high_4w_retry2_60s_20261023_162543/analysis.json) | τ² Telecom | AgentFlow | Cloudflare | 40 × 3 | 37 / 38 / 35 | 83.33% | 91.67% | 32/40 = 80.00% |
| [RETAIL-BL, Oct 25](../results/tau2_retail/baseline_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261025_001405/analysis.json) | τ² Retail | Baseline | Google Vertex | 40 × 3 | 31 / 29 / 34 | 78.33% | 78.33% | 24/40 = 60.00% |
| [TELECOM-BL, Oct 24–25](../results/tau2_telecom/baseline_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261024_215123/analysis.json) | τ² Telecom | Baseline | Google Vertex | 40 × 3 | 17 / 21 / 19 | 46.67% | 47.50% | 11/40 = 27.50% |
| [SOP-BL, Oct 25](../results/sop_bench/baseline_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261025_001405/analysis.json) | Referral Abuse | Baseline | Google Vertex | 200 × 3 | 183 / 189 / 182 | 92.33% | 92.33% | 169/200 = 84.50% |

Final successes are counts, not percentages. The final mean is total final successes divided by all case-run pairs. All-three success requires the same case to pass in all three runs. First-attempt metrics exclude whole-case retries but include the configured node and provider retries. Final metrics include eligible scheduled whole-case retries (`max_retries=1`); they are not retry-free single-attempt estimates. No selective manual reruns contribute to these seven suites.

| Suite | First-attempt successes, runs 1 / 2 / 3 | First-attempt all-three success | Final non-completed statuses, runs 1 / 2 / 3 | Mean agent input K/case | Mean agent output K/case |
|---|---|---|---|---|---|
| SD-AF | 49 / 47 / 49 | 45/50 = 90.00% | 0 / 0 / 0 | 147.179 | 14.397 |
| SOP-AF | 196 / 196 / 193 | 186/200 = 93.00% | 2 / 0 / 2 | 82.961 | 11.676 |
| RETAIL-AF | 29 / 31 / 34 | 26/40 = 65.00% | 0 / 0 / 0 | 153.767 | 4.179 |
| TELECOM-AF | 34 / 33 / 33 | 24/40 = 60.00% | 0 / 1 / 2 | 245.643 | 13.851 |
| RETAIL-BL | 31 / 29 / 34 | 24/40 = 60.00% | 2 / 5 / 0 | 97.679 | 4.416 |
| TELECOM-BL | 16 / 21 / 19 | 10/40 = 25.00% | 12 / 14 / 12 | 120.470 | 7.818 |
| SOP-BL | 183 / 189 / 182 | 169/200 = 84.50% | 0 / 0 / 0 | 29.495 | 4.993 |

AgentFlow success follows the retained benchmark score of 1; native reward and executor completion can differ. Baseline success additionally requires completed execution, as in the retained reports. Non-completed statuses are recorded separately and are not removed from the denominator. Token means use recorded agent-only input/output across all retained attempts, divided by case-run pairs; 1 K = 1,000 tokens. Simulator/judge usage is excluded, and cached/reasoning subsets are not added again. Requests without returned usage remain unmeasured, so these are recorded totals rather than guaranteed complete consumption.

Smart Dispute uses `anthropic/claude-sonnet-5` for the simulator. Telecom and Retail configure that model for simulator and judge; Telecom's environment-assertion tasks need no judge calls in the retained Cloudflare suite. Referral Abuse needs only the agent model. AgentFlow uses full public conversation, JSON memory, 80 internal steps per node attempt, and each frozen graph's node-attempt budget. Baseline uses a 200-step budget. Saved provider settings use a 240-second request timeout, two provider retries, and 60-second rate-limit backoff; AgentFlow shares provider retries within a node, while other calls use request-level retries.

The Cloudflare/Vertex comparison changes provider route as well as architecture. Preserve those labels when reporting results. RETAIL-AF also retains native reference-replay `ValueError` diagnostics for cases 38, 39, 55, 64, and 68 in every run; the saved native scorer was unchanged and all final native evaluations completed. The source reports contain those caveats and the frozen settings. The old CSV's Smart Dispute count of 35 is not used here: the saved runs contain 50 cases.

## Single-run evaluations

| Evaluation and source | Benchmark / selection | Arm | Provider and model | Cases × runs; workers | Retained result |
|---|---|---|---|---|---|
| [Retail original run, Oct 25](../results/tau2_retail/agentflow_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261025_160242/rerun_backup/analysis.json) | τ² Retail, full test split | AgentFlow | OpenRouter → Google Vertex; `google/gemma-4-26b-a4b-it` | 40 × 1; 4 | First attempt 22/40 = 55.00%; scheduled final 23/40 = 57.50% |
| [Paystub archive, Sep 28](../results/paystub/eval_20260928_030658_0001/manifest.json) | Paystub, saved 51-page selection | AgentFlow | AWS; `global.anthropic.claude-sonnet-5` | 51 × 1; 10 | Historical score: 532/536 checks = 99.25%; 48/51 pages have every scored check correct; see value-checked reassessment below |

The original Retail run uses the same Vertex/Gemma and Sonnet simulator/judge setup as the repeated Retail baseline, with AgentFlow's 80-step node limit. Its scheduled final result contains 23 passes, five completed incorrect outcomes, and 12 execution failures across 44 retained attempts. Recorded agent token means are 128.219 K input and 4.965 K output per case. Its immutable pre-manual-rerun summary is [here](../results/tau2_retail/agentflow_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261025_160242/rerun_backup/run/summary.json).

The Paystub archive records `per_check_verdict_agreement`, `max_retries=2`, and one trial. All 51 executions and native evaluations completed. Its saved mean page score is 99.29%, distinct from the pooled 99.25% check accuracy. Reassessing the preserved [task records](../results/paystub/eval_20260928_030658_0001/tasks.jsonl) against the archived ground truth with the [archive rescoring helper](../results/paystub/eval_20260928_030658_0001/rescore_against_ground_truth.py), which imports the current verdict/value-matching functions, gives **530/536 checks = 98.88%, 46/51 fully correct pages, and 98.91% mean page score**. The two additional disagreements are `Expected_Fields` on tasks 6 and 24. This is a rescoring of saved outputs, not a new model execution or a test of the current graph. The historical artifacts remain unchanged; do not label the original 99.25% as the current value-checked score.


## Selective reruns retained for operational diagnosis

These are successive states of the same Retail run, not independent trials and not replacements for its scheduled result above. The user explicitly authorized fresh attempts only for execution failures. All earlier attempts remain saved.

| Retail run state | Cumulative extra manual attempts | Retained attempts | Passes / 40 | Completed incorrect | Execution failures | Agent input K/case | Agent output K/case | Source |
|---|---|---|---|---|---|---|---|---|
| Original scheduled result | 0 | 44 | 23 = 57.50% | 5 | 12 | 128.219 | 4.965 | [Original](../results/tau2_retail/agentflow_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261025_160242/rerun_backup/analysis.json) |
| After manual round 1 | 12 | 56 | 25 = 62.50% | 6 | 9 | 157.598 | 6.015 | [Round 1](../results/tau2_retail/agentflow_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261025_160242/rerun_backup_2/analysis.json) |
| After manual round 2 | 21 | 65 | 30 = 75.00% | 8 | 2 | 200.113 | 8.399 | [Round 2](../results/tau2_retail/agentflow_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261025_160242/rerun_backup_3/analysis.json) |
| After manual round 3 | 23 | 67 | 30 = 75.00% | 8 | 2 | 206.473 | 8.623 | [Final retained state](../results/tau2_retail/agentflow_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261025_160242/analysis.json) |

The 75.00% result includes selective manual reruns and must not be presented as the original one-run performance. First-attempt success remains 22/40 throughout. Token means include every retained agent attempt up to the corresponding state.

## Exclusions and verification

The [three Google Vertex Smart Dispute baseline runs](../results/smart_dispute/baseline_gemma26b_googlevertex_auto_high_4w_retry2_60s_20261025_001405/analysis.json) are excluded from accuracy tables. Their 150 cases recorded zero successful native tool events, and saved histories rejected `ask_customer` as unavailable. Their completed/zero-score labels do not make them a valid model-accuracy experiment. The seven-case Retail prompt-debugging subset, interrupted Telecom provider-debugging batches, single-case smoke tests, and reverted/unlaunched suites are also excluded.

Verification on 2026-10-26 recomputed first-attempt and final rates and all-three intersections for all seven repeated suites, checked equal case identities and unique final execution IDs across repeats, and compared every summary row with its saved case result. Tau2 selections match the pinned test splits. The Retail original and final rerun summaries were checked against their saved attempts; Paystub's historical counts were recomputed from all 51 task records and its outputs were separately reassessed with the current verdict/value helpers. Frozen source/settings reports remain linked through each suite. No new model experiment was run for this consolidation.

Most raw artifacts are Git-ignored under `benchmark/results/`. Relative links require those retained artifacts on another machine. The historical Paystub archive retains its manifest and task records in Git. This Markdown records the results and their limitations; it does not replace the underlying case evidence.

## Completed Haiku and Luna ablations

The previous Telecom ablations were withdrawn on 2026-10-26. Their replacement suite completed on 2026-10-27: 1,080 retained executions across three trials for both arms, both benchmarks, and both models. The [final ablation record](ablation_reruns_2026-10-26.md) contains all 24 per-run pass¹ and agent token means, all-three pass³, frozen settings, recovery provenance, and limitations. The final audit passed; all 900 outcomes completed before the final Luna restart were preserved.

| Benchmark | Model / provider | Arm | Pass¹ runs 1 / 2 / 3 | Pass³ |
|---|---|---|---|---|
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 50.00% / 55.00% / 50.00% | 25.00% |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 52.50% / 52.50% / 45.00% | 20.00% |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 87.50% / 80.00% / 95.00% | 70.00% |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 47.50% / 55.00% / 65.00% | 45.00% |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 12.00% / 12.00% / 16.00% | 6.00% |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 30.00% / 28.00% / 36.00% | 20.00% |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 82.00% / 92.00% / 84.00% | 64.00% |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 50.00% / 48.00% / 48.00% | 46.00% |

Pass³ requires the same case to pass every trial. All scored failures and 35 cases without completed native scoring remain in denominators; 17 retained requests lack usage. Excluded service/budget attempts and diagnostic consumption are disclosed separately. Luna trial 3 used three workers total with sequential benchmarks; all other runs used four workers per benchmark. Haiku used Sonnet 5 as simulator, while Luna used Luna through Codex. These runs therefore do not isolate a cross-model capability ranking and do not supply matched ordinary-AgentFlow/baseline controls for these models.

Historical recovery notes are preserved in the ablation record’s linked pre-finalization timeline. The earlier Gemma and Paystub suites above are unchanged.
