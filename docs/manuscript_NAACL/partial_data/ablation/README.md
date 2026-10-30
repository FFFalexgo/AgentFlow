# Ablation paper results

This directory contains eight three-run suites: `agentflow_full_policy` and `agentflow_llm_routing`, Haiku 4.5/OpenRouter and Luna 5.6/Codex, on Tau2 Telecom and Smart Dispute. The 24 arm-runs contain 1,080 retained outcomes. Result tables are in [ablation_reruns_2026-10-26.md](../ablation_reruns_2026-10-26.md).

## Layout

Each benchmark contains run folders named `<arm>_<haiku4_5|luna5_6>_run<1|2|3>`. Its `dataset.json` stores selected native cases and evaluation criteria once for all 12 arm-runs; `results.json` contains per-run metrics and matched-case Pass³ for each arm/model combination.

| File within each run | Contents |
|---|---|
| `run_settings.json` | Exact model IDs, provider settings, reasoning, workers, budgets, scoring information, and dataset/package references. |
| `progress.json` | Final states and attempt timestamps for the retained jobs. Replacement jobs are joined by native identity; `source_job` and `source_batch` retain their original locations. |
| `summary.json` | Per-case selected outcome, native identity, execution status, native-scoring completeness, measured usage, and aggregate metrics. |
| `cases/job_000.json`, etc. | The retained attempt's scores, checks, output, agent history, native scorer trajectory, diagnostics, token counts, and applicable final memory. |
| `package/` | One frozen graph, overlay, initial memory template and policy per arm-run, with required tool/hook definitions. Full-policy runs store the actual generated graph. Routing runs store the original graph. |
| `sources.json` | Parent and continuation batches, original settings/progress/request sources, package locations, and the source audit. |

Run-local `dataset`, `package`, and `result` references resolve from the run folder. Dataset source locations, `source_result`, and paths in `sources.json` resolve from the repository root. Original native trial values remain zero because each CLI invocation ran one trial; the enclosing folder and settings identify experimental run 1, 2 or 3. Logical job positions follow the complete benchmark selection, even when a continuation used different job numbers.

## Metrics and exclusions

Pass¹ is the fraction of all selected cases with completed native evaluation and native score 1. Execution status is also recorded. Pass³ requires the same native case to pass all three runs; benchmark-level `results.json` includes the successful case IDs. Failed cases and cases without native scoring remain in the denominator.

Smart Dispute was rescored offline on 2026-10-28 with scorer 2.0.0. Its primary score requires completed execution, the expected terminal outcome and no forbidden tool attempts. Procedure correctness and coverage remain diagnostic-only. The scorer replay used the frozen `dataset.json` criteria, saved `native_trajectory`, attempted calls and final business outcome. Of 600 retained executions, 568 were rescored and 32 without completed native scoring remain non-passes. Telecom scoring is unchanged. [rescoring.json](smart_dispute/rescoring.json) records every changed score and the matched-case Pass³ results.

Smart Dispute case files preserve `original_score` and `original_scoring_version`; their selected scores, run summaries and aggregate results use the new metric. `run_settings.json` retains execution-time scoring provenance. Raw results and their original audit remain unchanged and describe scorer 1.0.0. The [recalculation command](../../../docs/benchmarks/smart_dispute/README.md) reproduces the compact records without model or tool calls.

Recorded input/output totals are summed from retained request events by case and role, including returned usage from provider retries. Per-case means divide agent totals by all 40 Telecom or 50 Smart Dispute cases. Simulator/judge usage is stored separately. Cached input and reasoning output are subsets of input/output totals and must not be added again. Absent usage or token-detail fields are unmeasured, not zero. Codex does not supply the same usage breakdown as OpenRouter.

Exactly 83 OpenRouter outcomes are replaced by their authorized continuations; the other original outcomes remain selected. The old attempts and archived Codex incidents are excluded from all retained metrics. [exclusions.json](exclusions.json) preserves their separate counts, usage and raw-source locations, including readiness and diagnostic calls. The 250 excluded started case attempts remain in the raw archive, alongside the 1,080 retained executions. No selection is based on whether a scored case passed.

The retained data contains 35 cases without completed native scoring, 18 request errors and 17 requests without usage. These are distinct measures. Missing native scores remain failures; token averages with missing usage are lower bounds on actual consumption.

## Chain analysis evidence

Full-policy `history.entries` preserves ordered node IDs, statuses, node results, routing, tool invocations and usage; each case also has its own `final_memory`. LLM-routing histories preserve messages, tool calls and invalid calls, while `diagnostics.agent.steps` preserves the model-selected route. LLM routing does not produce executor memory; its package memory is a source template, not an executed case state. `native_trajectory` retains the exchanges used by the scorer.

Smart Dispute `dataset.json` contains the frozen loader's normalized backend state, private simulator facts and expected business-event dependencies, forbidden actions and terminal outcomes. Source case IDs and fixture paths are retained; runtime transaction/claim/writeoff/rule IDs use the original source indices. Telecom retains the selected raw tasks and their native evaluation criteria. These records support later chain-error classification; this export adds no inferred chain-error labels.

## Setup and retention

All roles request medium reasoning. Both arms retain the saved prompts and budgets; the Smart Dispute scoring revision above applies equally to both arms and models. Haiku uses a Sonnet 5 simulator through OpenRouter; Luna uses Luna for all roles through Codex. Luna run 3 used three workers across sequential benchmarks; other runs used four workers per benchmark. These simulator, provider and concurrency differences limit isolated cross-model conclusions. Ordinary AgentFlow/baseline controls are outside this ablation dataset.

The original data remains under `benchmark/results/ablations/haiku_luna_medium_20261026`. Console and request logs, launcher scripts, repeated configurations, rendered memory views, provider response payloads and internal reasoning metadata are omitted from this compact record. Observable actions, routing, native criteria, scores, failures and measured token totals remain available. Graph and policy snapshots preserve the original experiment content.
