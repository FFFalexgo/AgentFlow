# Ablation experiment results

Completed on 2026-10-27 at 15:38:52 EDT: 1,080 retained case executions across 24 arm-runs. The final audit passed at 15:44 EDT, confirming exact case coverage, matching native identities, unique results and requests, saved settings, independent token sums, and all-three pass³. Both benchmark queues and the sequential controller have exited. The reporting automation was deleted after final validation and record verification.

The final restart preserved all 900 previously completed outcomes, their scores, statuses, native-evaluation flags, and recorded usage. It ran exactly the remaining 180 Luna third-trial executions. All genuine scored failures remain in the denominators. The 83 authorized OpenRouter budget replacements are joined by original trial, arm, and native case ID; their original attempts remain archived separately.

## Definitions

Pass¹ is native full success (score 1) divided by all 40 Telecom or 50 Smart Dispute cases in that arm-run. Missing native evaluation is counted as failure and disclosed separately. Native success does not require the executor status to be completed. Each numbered run is a separate CLI invocation with one trial.

Pass³ is the proportion of the SAME native cases that succeed in ALL THREE runs. It is not success at least once. Token means are recorded agent input/output tokens divided by every selected case, including failures and returned usage from retries. Simulator and judge usage, readiness probes, diagnostics, and superseded attempts are excluded. Cached input and reasoning output are subsets and are not added twice. Missing usage is unmeasured, not zero; affected token means are lower bounds on actual consumption. Displayed means use decimal rounding to two places.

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
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 1 | 6/50 | 12.00% | 619,744.42 | 7,177.54 |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 2 | 6/50 | 12.00% | 602,903.66 | 6,856.36 |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 3 | 8/50 | 16.00% | 573,603.20 | 6,461.34 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 1 | 15/50 | 30.00% | 355,843.06 | 3,933.06 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 2 | 14/50 | 28.00% | 375,785.64 | 4,078.70 |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 3 | 18/50 | 36.00% | 402,807.00 | 4,207.86 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 1 | 41/50 | 82.00% | 579,344.68 | 4,478.44 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 2 | 46/50 | 92.00% | 671,862.08 | 5,310.36 |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 3 | 42/50 | 84.00% | 671,584.26 | 5,322.24 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 1 | 25/50 | 50.00% | 559,897.54 | 3,534.38 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 2 | 24/50 | 48.00% | 536,907.18 | 3,454.32 |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 3 | 24/50 | 48.00% | 567,849.04 | 3,485.60 |

## Consistency across all three runs

| Benchmark | Agent model / provider | Arm | Passed all three / cases | Pass³ |
|---|---|---|---|---|
| τ² Telecom | Haiku 4.5 / OpenRouter | Full policy | 10/40 | 25.00% |
| τ² Telecom | Haiku 4.5 / OpenRouter | LLM routing | 8/40 | 20.00% |
| τ² Telecom | Luna 5.6 / Codex | Full policy | 28/40 | 70.00% |
| τ² Telecom | Luna 5.6 / Codex | LLM routing | 18/40 | 45.00% |
| Smart Dispute | Haiku 4.5 / OpenRouter | Full policy | 3/50 | 6.00% |
| Smart Dispute | Haiku 4.5 / OpenRouter | LLM routing | 10/50 | 20.00% |
| Smart Dispute | Luna 5.6 / Codex | Full policy | 32/50 | 64.00% |
| Smart Dispute | Luna 5.6 / Codex | LLM routing | 23/50 | 46.00% |

## Missing scoring and usage

All 1,080 executions have retained outcomes. Native scoring completed for 1,045; 35 cases lack completed native scoring and remain failures. The retained request audit contains 38,876 requests, 18 request errors, and 17 requests without returned usage. These measures are distinct: native-evaluation failures can occur after successful model requests, and adapter validation errors can occur after a model response.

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

The final Luna restart produced no HTTP 429 errors. Telecom completed 3,861 successful requests with no missing native scoring or usage. Smart Dispute recorded 2,570 requests: 2,565 responses and five adapter errors caused by invalid model-generated tool arguments. Those five full-policy cases remain scored failures; they are not service-limit failures and were not retried. The affected task IDs are 2, 5, 22, 30, and 43, for ask_customer, Submit_Result_step_1, Submit_Result_step_3, Submit_Result_fraud_step_9, and Submit_Result_step_5 respectively. Their failed requests have no recorded usage. All 100 Smart Dispute third-trial cases received native scores.

## Setup and limitations

| Benchmark | Selection | Agent | Simulator / judge | Runs per arm | Workers |
|---|---|---|---|---|---|
| τ² Telecom | All 40 pinned test cases | OpenRouter anthropic/claude-haiku-4.5 | OpenRouter anthropic/claude-sonnet-5 | 3 | 4 |
| τ² Telecom | All 40 pinned test cases | Codex gpt-5.6-luna | Codex gpt-5.6-luna | 3 | 4 in runs 1/2; 3 in run 3 |
| Smart Dispute | All 50 cases | OpenRouter anthropic/claude-haiku-4.5 | OpenRouter anthropic/claude-sonnet-5; no judge | 3 | 4 |
| Smart Dispute | All 50 cases | Codex gpt-5.6-luna | Codex gpt-5.6-luna; no judge | 3 | 4 in runs 1/2; 3 in run 3 |

Both arms use medium reasoning for every role, full conversation, JSON memory, 80 internal steps per node/routing iteration, 40 customer exchanges, and 20 Telecom customer-tool turns. Each invocation uses num_trials=1 and max_retries=0; existing provider retries and graph node-attempt budgets are unchanged. The simulator seed is unset. The original queues could run concurrently with four case workers per benchmark. Only the final Luna third trials used three case workers total and sequential benchmarks, Telecom then Smart Dispute. This concurrency change is part of the reported setup.

agentflow_full_policy appends the complete benchmark policy to every existing node prompt and exposes all agent-side tools while preserving graph guidance and execution. agentflow_llm_routing uses the original graph, global agent-side tools, and the persistent model-controlled routing loop. Customer-only tools stay with the simulator. The frozen source, policies, datasets, model IDs, and retry budgets were preserved; no executor/schema changes or new TOML were introduced for these runs.

Haiku uses a Sonnet 5 simulator through OpenRouter; Luna uses Luna through Codex. Codex serializes chat/tool context into a structured-output request, while OpenRouter uses its chat/tool interface. OpenRouter routing defaults were not pinned. These simulator and provider differences, the trial-3 concurrency change, three-repeat sample size, unset seeds, and excluded service interruptions limit pure agent-model comparisons. Medium reasoning does not imply equal reasoning computation. This suite includes the two ablation arms only and does not provide matched ordinary-AgentFlow or baseline controls for these models.

Smart Dispute scoring is deterministic. The selected Telecom cases use environment assertions, with additional action checks on 12/40 cases; none uses an LLM judgment reward. Generated graph.json and overlay.json packages were previously verified byte-for-byte identical across both models and the first two trials.

## Excluded attempts and recovery

The following 250 started case attempts are outside the 1,080 retained outcomes, for 1,330 total started case attempts across retained and excluded work. They include 243 superseded outcomes and seven interrupted attempts. Unstarted cases, readiness checks, and diagnostics are not case attempts. Every replacement was authorized for provider-affected or unfinished identities; no ordinary scored success or failure was selected for retry.

| Excluded attempt group | Case attempts | Requests | Requests without usage | Agent input / output | Simulator input / output |
|---|---|---|---|---|---|
| First Telecom Codex incident | 80 | 96 | 86 | 20,750 / 238 | 96,543 / 878 |
| Second Telecom Codex incident | 80 | 97 | 88 | 23,887 / 106 | 82,867 / 874 |
| Interrupted Smart Dispute Codex attempt | 4 | 6 | 1 | 111,988 / 872 | 0 / 0 |
| First three-worker Telecom interruption | 3 | 11 | 2 | 58,159 / 423 | 71,017 / 570 |
| OpenRouter budget-affected attempts | 83 | 238 | 83 | 2,131,213 / 19,707 | 187,407 / 3,497 |

The first incident metadata described zero successful agent responses and ten simulator responses. The final audit of its preserved request log instead finds two agent responses and eight simulator responses, with 20,750 recorded agent input and 238 output tokens. The table follows the request log; original incident metadata is preserved as historical evidence. This correction does not affect retained case statistics.

The OpenRouter cap required exactly 83 replacements: 36 Telecom and 47 Smart Dispute, while 97 unaffected Haiku third-trial outcomes were retained. The original attempts contain 238 requests, including 83 without usage. All three continuation batches finished, and their dedicated audit passed. Codex recovery archived two failed Telecom batches, four interrupted Smart Dispute cases, and then three interrupted Telecom cases before the final successful restart. The precise historical backend throttle remains unknown; isolated successes and reduced concurrency did not establish sustained readiness. The final restart had no new rate-limit failures.

Nineteen isolated Codex diagnostics consumed 579,632 recorded input and 1,255 output tokens and executed no benchmark case. Eight saved Codex readiness checks recorded 61,840 input and 250 output tokens; one failed check has no usage. Two OpenRouter readiness calls recorded 53 input and 43 output tokens. These calls are excluded from all per-case means. All excluded usage is recorded consumption only and does not estimate missing usage.

## Observed full-policy performance gap

The gap is present in the first two trials: Smart Dispute full-policy Haiku passed 6/50 in each run, while Luna passed 41/50 and 46/50. The scoring function is deterministic and checks required business operations, dependency order, forbidden calls, and terminal outcome; it does not ask either model to grade itself. Telecom's selected cases use environment assertions, with action checks on 12/40 cases; none of these cases uses an LLM judgment reward. Generated graph.json and overlay.json files are byte-for-byte identical across both models and the first two trials for each benchmark.

| Smart Dispute full-policy diagnostic | Haiku run 1 | Haiku run 2 | Luna run 1 | Luna run 2 |
|---|---|---|---|---|
| Cases | 50 | 50 | 50 | 50 |
| Passes | 6 | 6 | 41 | 46 |
| Failed required procedure/dependency checks | 36 | 35 | 9 | 3 |
| Cases with forbidden tool attempts | 15 | 13 | 0 | 0 |
| Incorrect terminal outcome | 18 | 20 | 9 | 4 |
| Cases calling create_dispute_claim in the initial authentication node | 32 | 31 | 0 | 0 |

Failure categories overlap. The early-call diagnostic measures action timing, not an additional scoring rule. For source case p01, the CAD 20.69 Domino's dispute requires the small-value TSYS write-off. Haiku opened a regular claim during authentication in both runs, omitted the required write-off, and ended on an incorrect branch. Luna followed the graph to the write-off action and passed both times. Full-policy access exposes all agent tools at every node; these observations suggest the models respond differently to that combination of global instructions and local workflow guidance. They do not prove a general capability ranking.

On Telecom, Haiku has 13 and 12 needs_review executions whose last node error is that the customer interaction has ended. Native scoring still runs; zero and two of these cases respectively pass the task criteria. These errors are distinct from provider 429s and require conversation-level inspection before assigning their cause to agent behavior versus simulator behavior.

The cross-model comparison is confounded: Haiku uses a Sonnet 5 customer simulator through OpenRouter, while Luna uses Luna through Codex. The Codex provider serializes the chat and tool catalog into a structured-output request; OpenRouter uses its chat/tool interface. Medium reasoning is requested for both, but is not a guarantee of equal reasoning computation. The strongest next control is ordinary AgentFlow versus full-policy under each fixed model/provider/simulator setup, followed by a matched-simulator comparison if comparing models. Those additional runs have not been launched.

## Evidence and preservation

The [final audit](../results/ablations/haiku_luna_medium_20261026/final_validation.json) verifies all 1,080 unique executions/results, 24 arm-runs, exact 40/50 case coverage, matched native identities across models/arms/trials, the exact 83 authorized replacements, saved settings including per-batch workers, request uniqueness/completion, independent role token sums, and all-three success intersections. The [accounting supplement](../results/ablations/haiku_luna_medium_20261026/final_accounting_supplement.json) verifies the 900 preserved outcomes and separately sums excluded usage directly from archive request logs without following historical absolute result paths.

The [suite plan](../results/ablations/haiku_luna_medium_20261026/plan.json), [source snapshot](../results/ablations/haiku_luna_medium_20261026/snapshot/), [dependency list](../results/ablations/haiku_luna_medium_20261026/dependencies.txt), [report JSON](../results/ablations/haiku_luna_medium_20261026/report.json), [generated report](../results/ablations/haiku_luna_medium_20261026/report.md), [audit script](../results/ablations/haiku_luna_medium_20261026/validate_final.py), and per-batch settings, results, node histories and request logs retain the evidence. The [OpenRouter selection](../results/ablations/haiku_luna_medium_20261026/openrouter_resume_plan.json), [continuation audit](../results/ablations/haiku_luna_medium_20261026/haiku_continuation_validation.json), [unfinished Luna selection](../results/ablations/haiku_luna_medium_20261026/unfinished_resume_20261027.json), and [provider recovery selection](../results/ablations/haiku_luna_medium_20261026/luna_provider_recovery_selection.json) document recovery scope.

The [completed two-run record](../results/ablations/haiku_luna_medium_20261026/completed_two_runs/ablation_record.md), [pre-finalization timeline](../results/ablations/haiku_luna_medium_20261026/record_before_finalization.md), before_openrouter_resume directory, and all three incident directories remain preserved. Earlier withdrawn ablations remain outside the active results tree in .tmp/withdrawn_ablations_20261026 and are excluded. Most raw artifacts are Git-ignored; their links require the retained result directory on another machine.
