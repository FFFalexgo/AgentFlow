# Plan 05: Smart Dispute Integration

Revised 2026-09-13. Status: pending access to the intended internal components and their actual APIs. No Smart Dispute source, registration, or integration is present in the inspected workspace.

Baseline: [Current status](current_status.md). Index: [Evaluator status and plans](README.md). Plan 04 need not be complete first.

## Outcome and scope

Execute selected approved Smart Dispute cases through `await benchmark.evaluate(agent)`, call the native evaluator, and save the results in approved storage. Supply a registered `Evaluator` subclass for configuration and batch execution through the existing central CLI. Reuse the current lifecycle, agents, model setup, tools, workers, retries, and persistence while keeping internal business logic and private grading inputs with the benchmark.

Place the integration under `benchmark/integrations/smart_dispute/` in the approved workspace, focused tests under its `tests/` directory, and non-sensitive usage notes under `docs/benchmarks/smart_dispute/`. Use `__init__.py`, `provider.py` for native case behavior, `evaluator.py` for the registered subclass, and focused tests. Add a run configuration and user registry entry once the actual source and selections are known. Add other modules only for demonstrated responsibilities.

Do not copy proprietary source/data into this repository without authorization, reproduce native business rules, or create another agent runner, provider factory, environment framework, or results writer.

## 1. Identify the components and data boundary

Inspect the authorized source and document its exact callable interfaces before writing the integration:

| Component | Required finding |
|---|---|
| Configuration and selected cases | Approved loader, source version, stable identifiers, ordering, and repetitions |
| Agent inputs | Which policy, case text, and evidence the selected agent/model may receive |
| Executable capabilities | Existing tools, retrieval, or workflow functions needed by the selected cases, their schemas, and resource ownership |
| State and interaction | Required case initialization, mutations, terminal rules, and any simulator; do not presume a simulator or environment is needed |
| Native evaluator | Required evidence/state, authoritative score and component meanings, and examples with known outcomes |
| Artifacts | Approved output location and which visible history, diagnostics, identifiers, and provenance may be retained |

Use the existing internal configuration directly where possible. Keep missing source, model-access, or storage details as explicit dependencies; do not infer proprietary schemas or introduce placeholder APIs that become an implementation contract.

Choose one approved representative development case and a synthetic counterpart for ordinary tests. Keep proprietary scoring examples and source attribution in their approved location when they cannot be published here.

## 2. Implement the smallest prepared case

Use `SmartDisputeBenchmark(Benchmark)` and one prepared-case implementation. Preserve native data types and callable implementations.

| Existing API | Smart Dispute responsibility |
|---|---|
| `cases()` | Yield only selected approved native executions in stable order |
| `task_id(case)` | Return an identifier approved for the request and persisted records |
| `native_ids(case)` | Supply permitted source metadata before preparation; numeric index/trial are optional |
| `prepare_case(case)` | Return visible inputs and approved native tools bound to fresh case-owned state |
| `PreparedCase.open()` | Allocate resources requiring lifecycle cleanup after the loop owns the case, when needed |
| `PreparedCase.evaluate(report)` | Invoke the native evaluator using private grading inputs and required execution evidence |
| `finalize_result(case, prepared, result)` | Attach permitted benchmark diagnostics and evaluation completeness when needed, preserving primary failures and identity |
| `PreparedCase.close()` | Release case-owned resources, including partially opened resources; do not close caller-owned clients |

Let native APIs discover tool capabilities when available. Expose the required functions through `EvaluatorTool`; use the shared index and LangChain conversion. Keep native validation and mutation behavior. Record native execution evidence only when the evaluator requires it, with one owner for state and trajectory. Reuse `ToolSession` for case-owned validation, serial execution, and call/result recording when those responsibilities are needed; use `ModelConversation` only if native discovery establishes an interactive model role.

Inherit the shared evaluation loop. It already correlates requests, reports, and scores, retains native identity on ordinary failures, finalizes once, and cleans up. A report with status `failed` skips native scoring and retains the shared agent-error result. Do not work around that behavior by reexecuting the agent or scoring in the finalizer. Document any proven mismatch with a native evaluation requirement before changing the shared contract.

## 3. Use the existing model and persistence boundaries

Callers supply the agent and any native-required simulator/judge models. Use only model endpoints permitted for the selected data; the existing `ModelProvider` can supply configured role models when applicable. If it owns the model scope, it also owns client cleanup. No benchmark-specific model-selection layer is needed.

AgentFlow receives the matching validated policy graph separately from the benchmark. Use synthetic input and a synthetic graph for offline tests; use approved policy assets for internal acceptance. Do not place hidden grading instructions in graph documents or tool schemas.

Select permitted tool outputs before returning them to the agent: they may enter prompts, executor workspaces, and reports during execution. Keep private evaluator inputs in the case or native facilities. The finalization hook only changes `BenchmarkResult`; it cannot sanitize an `AgentReport` or erase previously written workspace artifacts.

For direct `Benchmark.evaluate` callers, call `save_run_results(run, approved_output_dir, permitted_provenance)` after evaluation. For registered batch execution, the shared `Evaluator` already saves results; supply the permitted output directory and group provenance through its existing configuration/preparation boundary. The writer preserves output, history, artifact references, scores, identifiers, and diagnostics and performs no redaction. Configure workspace storage before execution and ensure those fields are permitted at their points of creation. The shared loop's type-only automatic exception diagnostics do not sanitize arbitrary native tool errors or caller-supplied report contents.

Record allowed source/data versions, selected case IDs, model/graph settings, and repetitions. Use the existing execution-ID layout when no numeric index exists. Do not invent indices, new identifier hashes, a separate manifest, or a parallel persistence format.

**4. Register the existing batch contract**

Implement `SmartDisputeEvaluator` in the integration's `evaluator.py`, following the [current subclass guide](../../docs/evaluator/instructions.md) and [integration developer guide](../../docs/benchmarks/developing.md). This is the repository's integration class, not a proposed native Smart Dispute API.

| Subclass boundary | Smart Dispute responsibility |
|---|---|
| `config_type` | Extend `EvaluatorConfig` only with required native settings; validate permitted selectors, paths, and values |
| `model_roles` | Declare agent and only the additional model roles actually required by native components |
| `prepare()` | Read and validate approved cases without model calls or writes; return ordered `EvaluationGroup` values |
| `EvaluationGroup` | Supply task IDs, one fresh benchmark constructor per task, approved baseline policy text, and permitted provenance |
| `preflight()` | Add a native probe only when required; it runs after output initialization and may call models |
| `metrics` | Select native numeric components suitable for progress display, if useful |

Constructors consume the shared base's attempt-owned model mapping and return independent benchmarks. Group names select AgentFlow packages under `graph_root/<group>/package`; the baseline receives the equivalent approved public policy through `baseline_prompt`. Avoid placing privileged instructions in either representation.

Register the class in the existing user-owned TOML registry and create `benchmark/configs/smart_dispute.toml` only after valid source IDs, model access, graph paths, and storage are established. Use `evaluator.cli --config ... --dry-run` for native selection and graph validation. This config does not exist yet. No central parser edit, hardcoded benchmark import, model factory, worker pool, or result writer is needed.

Start with one case, one worker, one trial, and no fresh retries. Existing retry support requires one case per constructor and `num_trials=1`; planned independent trials require `max_retries=0`. Direct `Evaluator.run()` is silent, while the CLI owns console reporting. The observed shared progress-write issue remains tracked in [Tau2 follow-ups](TAU2_FOLLOW_UPS.md); successful synthetic checks do not resolve that batch reliability issue.

**5. Verify and accept**

| Stage | Exit evidence |
|---|---|
| Native discovery | Actual interfaces, selected cases, visible/private fields, resource ownership, model access, and output location are known |
| Synthetic offline execution | A scripted shared agent exercises tool calls, mutations, native-input mapping, and result mapping using non-sensitive fixtures |
| Lifecycle and persistence | Relevant success/failure paths preserve approved identity and primary outcomes, close owned resources, and write valid shared records |
| Data boundary | Synthetic private sentinel values stay out of requests, tool outputs, workspace artifacts, reports, logs, and saved diagnostics |
| Native scoring | Approved positive and negative examples agree with the internal evaluator's expected results |
| Registered CLI | The selected subclass loads without core/parser edits; its config validates native selections and graphs without clients or writes; declared model roles and saved provenance are correct |
| Internal live acceptance | Selected approved development cases run through AgentFlow and baseline with the native evaluator, preserving all outcomes in approved storage and reporting each architecture separately |

Keep ordinary tests deterministic and offline under `benchmark/integrations/smart_dispute/tests/`. Run them with relevant existing evaluator tests using `.\.venv\Scripts\python.exe -m pytest` once they exist. Internal-component and model tests are separate opt-in checks in the authorized environment. Verify that importing the shared evaluator does not require Smart Dispute and that this integration does not depend on Tau2 or SOP-Bench.

If a native requirement cannot fit the current shared contracts, explain it with a non-sensitive structural example and a focused core test. Make only the smallest justified shared change; keep confidential domain details in the integration.

Completion requires functioning native execution/scoring, the registered subclass and configuration, focused passing tests, and documented internal live outcomes. Synthetic tests alone cannot establish completion. Distinguish completed low scores from execution/scoring failures and report planned, scored, and missing cases. Document the different baseline and AgentFlow budgets before making comparative claims. Publishing internal assets, changing access controls, adding scheduling infrastructure, or rebuilding internal orchestration is outside this plan.
