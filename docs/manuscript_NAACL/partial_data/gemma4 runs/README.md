# Paper results

This directory contains the six retained Google Gemma 4 26B A4B three-run suites: Baseline and AgentFlow on SOP-Bench Referral Abuse, Tau2 Retail, and Tau2 Telecom. The 18 runs contain 1,680 selected outcomes and 1,699 recorded attempts, including scheduled retries. The human-readable result tables are in [experiments_2026-10-26.md](../experiments_2026-10-26.md).

## Layout

Each benchmark has six run folders named `<baseline|agentflow>_gemma4_26b_a4b_run<1|2|3>`. Its `dataset.json` stores the selected native cases and evaluation criteria once for all six runs. Its `results.json` contains the two methods' per-run metrics and matched-case Pass³ results.

| File within each run | Contents |
|---|---|
| `run_settings.json` | Model IDs, provider routing, reasoning, worker count, budgets, scoring version where recorded, and dataset/package references. |
| `progress.json` | Final job states, attempt counts and timestamps, linked to compact case files. Repeated outcome payloads are omitted. |
| `summary.json` | Per-job selected outcome, native identity, execution status, score, measured usage, and aggregate run metrics. |
| `cases/job_000.json`, etc. | Every recorded attempt for that job, its selected-outcome flag, native scores and checks, agent history, native evaluation trajectory, and final memory when applicable. |
| `package/` | One copy of the run's policy and, for AgentFlow, its frozen graph, initial memory, overlay and memory hook when present in the source package. Baseline has no execution graph. |
| `sources.json` | Original run, result summary, request-usage source, dataset snapshot, and package locations, relative to the repository root. |

Paths in `summary.json`, `progress.json`, and `run_settings.json` are relative to that run folder. `source_run`, `source_result`, dataset `source_files`, and paths in `sources.json` are relative to the repository root. Original native trial numbers remain unchanged; the enclosing run folder and its settings identify experimental run 1, 2, or 3.

## Metrics

`summary.json` contains `metrics` and `cases`. Each case's `passed` value preserves the retained suite's success rule: baseline requires native score 1 without an execution failure; AgentFlow uses native score 1. Execution failures and missing native evaluations remain separately recorded. One AgentFlow outcome has full native reward despite an execution failure; the export preserves both facts. These data have not been rescored or selectively retried.

Pass¹ is `sum(case.passed) / len(cases)`. Pass³ matches the same native `task_id` across all three runs and requires `passed` in every run. Benchmark-level `results.json` includes the matching successful IDs. All selected cases remain in the denominator.

Per-case `recorded_usage_by_role` sums every scheduled attempt and provider retry associated with that case. Run metrics sum these case totals. Mean agent input/output tokens divide the agent totals by all selected cases, including failures. Judge preflight usage is separate in `preflight_usage_by_role`. Cached input and reasoning output are subsets of the input/output totals; do not add them again. `requests_without_usage` records unmeasured requests, not zero-token requests. No raw request logs are required to recompute the saved aggregates.

## Chain analysis evidence

Use each case's selected attempt for the retained outcome and its other attempts when studying retries. AgentFlow `history.entries` retains ordered node IDs, results, routing decisions, statuses, tool invocations, and per-node usage. Baseline `history` retains messages, tool calls, invalid calls, and usage. `native_trajectory` retains the tool and customer exchanges consumed by the benchmark scorer. These are complementary agent and evaluator views.

The package's `memory.json` is the initial template and is stored once per run. Each AgentFlow attempt also retains its own `final_memory`, because this is case-specific evidence. Selected dataset records provide the expected answers or native evaluation criteria. Chain-error annotations are not inferred by this export; they require an explicit classification rule grounded in the relevant policy and criteria.

## Retention

The original runs remain under `benchmark/results/`. This compact Git-visible record omits console logs, request-event logs, launcher scripts, repeated configurations and policies, rendered memory views, and provider response payloads/internal reasoning from baseline message metadata. Observable actions, results, invalid tool calls and measured token counts remain available. No ablations, Smart Dispute runs, or legacy single-run experiments are included.
