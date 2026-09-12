# Plan 04: SOP-Bench Integration

Status: next integration priority as of 2026-09-12; pending native source/API discovery. No SOP-Bench source or integration is present in the inspected workspace. Existing manuscript diagrams are not executable benchmark source. [Tau2 follow-ups](TAU2_FOLLOW_UPS.md) are deferred separately.

Baseline: [Current status](current_status.md). Index: [Evaluator status and plans](README.md).

## Outcome and scope

Run and natively score a representative SOP-Bench case through `await benchmark.evaluate(agent)`, then execute that case through the existing `benchmark.experiments` command and save the paired report/result through the shared writer. The integration must demonstrate how little new benchmark code the current bridge requires.

Implementation belongs under `benchmark/integrations/sop_bench/`, focused tests under its `tests/` directory, and usage/source notes under `docs/benchmarks/sop_bench/`. Start with `__init__.py`, one `provider.py`, and focused tests. Split loading, recording, or scoring into another module only when actual implemented responsibilities justify it.

Reuse native loaders, executable tools, data definitions, and evaluator functions where available. Do not use the benchmark's agent runner, model-selection loop, CLI, scheduler, or results writer. Do not replicate Tau2's customer simulator, role registry, state synchronization, trajectory schema, or scoring components unless SOP-Bench actually requires the same behavior.

## 1. Establish the native mapping

Obtain the intended SOP-Bench source and version before implementing its runtime interface. Record the following in its benchmark documentation:

The immediate missing input is the intended repository or local source path and dataset version. Once supplied, inspect its loader, tool bindings, and scorer and fill in the mapping below with actual symbol names and source locations. Select one existing development case and establish its native expected score before writing the bridge. Do not start by creating model classes, an environment, or a new runner.

| Evidence to inspect | Decision required |
|---|---|
| Native configuration and case loader | Exact calls for the selected SOP, tasks, ordering, stable IDs, and repetitions |
| SOP and task fields | Inputs visible to the agent versus private ground truth and scoring instructions |
| Native tool definitions and implementations | How to obtain the complete case tool surface, its schemas, bound state, and any resources |
| Evaluator and expected input types | Required final output, tool activity, state, termination, and native score/component meanings |
| Existing tests/examples | One positive and one negative native scoring example usable as an offline oracle |
| Source dependencies and license | Minimal permitted reuse boundary and source attribution |

Referral Abuse is a candidate development case only if the selected source provides it. Record the actual selected case ID and SOP; do not invent loader, environment, or evaluator APIs. A missing source interface is an unresolved implementation dependency, not a reason to create a speculative wrapper framework.

## 2. Implement against the existing hooks

Use `SOPBench(Benchmark)` and a stateful prepared case. Retain native task/configuration objects where they are already suitable; add no parallel schema that merely repeats them.

| Existing API | SOP-Bench responsibility |
|---|---|
| `cases()` | Yield the explicitly selected native executions in stable order, preserving configured repetitions |
| `task_id(case)` | Return the native task ID or stable source locator |
| `native_ids(case)` | Return useful source identifiers before preparation; include index/trial only when meaningful |
| `prepare_case(case)` | Return fresh case-owned state, approved visible inputs, and bound `EvaluatorTool` values |
| `PreparedCase.open()` | Initialize resources after ownership transfers to the loop, if needed; otherwise keep the default |
| `PreparedCase.evaluate(report)` | Call the native evaluator with private grading inputs and required execution evidence; return `BenchmarkResult` using the report's execution ID |
| `finalize_result(case, prepared, result)` | Attach available native diagnostics or an incomplete-evaluation indicator when needed, preserving identity and failure status |
| `PreparedCase.close()` | Release resources owned by that case; keep caller-owned model clients open |

Use native tool discovery when available and preserve tool names, schemas, and executable functions. The shared tool index already checks duplicates and preserves bound objects. Add a recording closure only when the native evaluator requires evidence unavailable from the existing report or tool runtime. Keep one owner for any mutable state or recorded trajectory.

If calls must be recorded, use the existing `ToolSession` for execution and recording. If native cases require a model-backed participant with tools, use `ModelConversation` for its bounded response loop. Otherwise omit both. Do not port Tau2's wrappers or recreate shared call validation, result pairing, and model-message handling.

Inherit `Benchmark.evaluate`. The shared loop already allocates execution IDs, preserves native identity through failures, invokes the lifecycle hooks, and skips scoring for an agent report with status `failed`. Do not add an attempt registry, a post-run identity repair, or a second execution loop. If native evaluation fails, retain the shared evaluation-error outcome; do not label its zero placeholder as a completed native score.

## 3. Connect agents and save results

The caller supplies an `AgentFlow` with a matching, validated SOP graph package or loaded `PolicyGraph`. Graph generation is a separate upstream activity. A `BaselineDeepAgent` can use the same benchmark instance type for comparison without a second integration path.

Accept simulator/judge models only if native source inspection establishes that they are needed. Model creation stays with the caller, using existing `ModelProvider` configuration if desired. The integration neither selects Codex/AWS/OpenRouter nor creates another provider configuration layer.

After evaluation, call `save_run_results(run, output_dir, provenance)`. Record the native source/data version, selected SOP/case IDs, repetitions, graph version, and actual model settings. Use the existing execution-ID directory layout for sources without numeric indices. Keep different experiment groups in distinct output directories and combine their records with `save_summary` when needed.

For repeatable execution, add only native selection and preflight code in `benchmark/integrations/sop_bench/experiments.py`. It supplies fresh benchmark constructors and provenance to the existing Python `run()` function. Keep scheduling, retries, model lifetime, progress, and persistence in `benchmark/experiments.py`; no per-run Python or monitoring scripts.

The current CLI supports only Tau2. Once the native mapping is known, extend its explicit benchmark selection to include `sop_bench`, resolving the selected benchmark from TOML or flags before adding native arguments. Move the current assumptions about `config.domain`, `config.task_ids`, required model roles, `expected_node_limit`, and environment/action metric names behind the selected integration's existing preparation functions. Keep generic CLI flags and `--status` shared. This change has two concrete benchmark callers; it needs no plugin discovery or new configuration/factory class.

Add `benchmark/configs/sop_bench.toml` only after valid native IDs, required model roles, and graph paths are established. The intended entry point is `.\.venv\Scripts\python.exe -m benchmark.experiments --config benchmark/configs/sop_bench.toml`, with `PYTHONPATH=src`. That configuration does not exist yet. Start acceptance with one worker, one explicit case, and no retries so a failed first attempt remains visible. Tau2's limits, simulator, and score names are not defaults for this benchmark.

## 4. Verify and accept

| Stage | Exit evidence |
|---|---|
| Native discovery | Actual APIs, source version, selected case, visibility rules, and native scoring examples are documented |
| Offline case execution | A scripted shared `Agent` invokes real bound native tools; state/output and native score match independently specified expectations |
| Lifecycle and persistence | Preparation, opening, agent, and scoring failures retain identity; owned resources close; native components and provenance survive the shared writer |
| Scoring fidelity | Native positive and negative examples produce the expected different scores; no grading data leaks into visible inputs or saved diagnostics |
| CLI integration | SOP-Bench dry-run validates real selections without clients or writes; the existing Tau2 dry-run and shared batch tests still pass |
| Live acceptance | The shared CLI runs at least one explicit development case through AgentFlow and the native evaluator with configured models; its first-attempt outcome, native score/components, required tool evidence, and provenance are saved and documented |

Place deterministic tests under `benchmark/integrations/sop_bench/tests/`. Run those tests and relevant existing evaluator tests with `.\.venv\Scripts\python.exe -m pytest` once the tests exist. Mark source-dependent or live-model checks separately. Include import isolation: the evaluator must import without SOP-Bench installed, and this integration must not depend on Tau2.

If a concrete native requirement cannot fit the shared contracts, document the failing case and a small benchmark-independent example before making the smallest necessary shared change. Do not extend the core merely to match a native convenience API.

Completion requires the native integration, shared CLI selection, focused passing tests, and reviewable live outcomes, including failures. An API mapping or synthetic-only demonstration does not complete this plan. Full-suite benchmarking, new scheduling infrastructure, and executor changes are outside this first integration. Existing worker/retry support is reused rather than reimplemented.
