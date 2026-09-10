# Subplan 4: SOP-Bench Integration

Status: planned; Subplans 1–2 implemented

Parent plan: [Evaluator Bridge Implementation Subplans](README.md)

Depends on: [Core evaluator and tau2](01_CORE_AND_TAU2.md) and [Results persistence](02_RESULTS_PERSISTENCE.md)

## Goal

Implement SOP-Bench as the second benchmark integration without changing the public API or adding another execution loop.

```python
from evaluator import AgentFlow
from benchmark.integrations.sop_bench import SOPBench

agent = AgentFlow(policy_graph_package, model=agent_model)
benchmark = SOPBench(sop_bench_config)
run = await benchmark.evaluate(agent)
```

## Scope

Benchmark integration (outside the core):

```text
benchmark/integrations/sop_bench/
```

Tests live with the integration:

```text
benchmark/integrations/sop_bench/   # focused offline SOP-Bench tests
```

The implementation reuses the `src/evaluator` core (`contracts.py`, `evaluate.py`, `agentflow.py`) without adding a SOP-Bench-specific runner, scheduler, output writer, agent loop, or configuration framework, and without adding any SOP-Bench code to `src/evaluator`.

## Entry checks

Before coding:

1. Use the completed shared contracts and per-case persistence API from Subplans 1–2.
2. Confirm the supported SOP-Bench version and its APIs for SOP loading, task loading, tool specifications, tool implementations, traces, ground truth, and evaluation.
3. Identify the smallest representative benchmark used for development, beginning with Referral Abuse when available.
4. Confirm which SOP text and task fields are agent-visible and which fields are evaluator-only.

## Implementation tasks

Implement `SOPBench` with native configuration retained directly.

`SOPBench.cases` must:

- Load the selected SOP benchmark and tasks through SOP-Bench APIs.
- Preserve provider ordering unless the native configuration explicitly selects another order.
- Expand configured repetitions into independent case executions.
- Avoid copying SOP-Bench configuration into a bridge-owned schema.

`SOPBench.task_id(case)` returns the stable native task ID or source locator. The shared evaluator assigns each attempt's `execution_id`; the integration does not generate it.

`SOPBench.prepare_case` must:

1. Create fresh case-owned state for the attempt.
2. Retain the native task, ground truth, and evaluator inputs as hidden prepared-case state.
3. Supply prepared-case `text` and documents from only the allowed SOP and task input; the shared evaluator constructs `AgentRequest`.
4. Wrap native tools with their authoritative names, descriptions, input schemas, and implementations.
5. Record provider-native calls and results required by SOP-Bench metrics.
6. Return a prepared case whose evaluator calls the native SOP-Bench evaluator.
7. Release any task-owned resources during `close`.

The provider module must not call SOP-Bench's CLI, model loop, worker orchestration, output writer, or built-in agent selection. The configured bridge `agent` remains the only system under test.

After evaluation, the caller saves through `save_run_results(run, output_dir, provenance)`. Preserve the original source index in `native_ids["index"]` and the trial number when repeated. Ensure failed results also receive their known source identity before saving, following the existing tau2 runner pattern. Put benchmark version, selected SOP/tasks, and model/graph settings in caller provenance. Native scores and component meanings remain benchmark-owned; the shared summary is a list of case records, not a score aggregate. Use `create_eval_run_dir` only when an output location is needed before execution and pass its `cases/` subtree as AgentFlow's store root. Do not change executor APIs or add another persistence format.

## Shared-contract change rule

Do not change a shared evaluator contract merely to match a provider convenience API. Adapt SOP-Bench at `prepare_case` with plain functions or a small stateful prepared-case object.

If SOP-Bench demonstrates information that cannot be represented without loss, document the concrete failing task and update the shared contract with a focused core test before changing the SOP-Bench integration.

## Tests

The SOP-Bench integration tests (under `benchmark/integrations/sop_bench/`) cover:

- Native benchmark and task selection.
- Deterministic configured repetitions.
- Allowed SOP and task input mapping.
- Exclusion of ground truth and evaluator assertions from `AgentRequest`.
- Native tool names and input schemas.
- Native tool implementation invocation.
- Provider trajectory fidelity.
- Native evaluator invocation and score mapping.
- Cleanup after success and failure.
- Stable task identity and `execution_id` correlation across requests, reports, and scores.
- Saved case records and summary links preserve native scores/components, provenance, source indices, trials, and failure diagnostics without exposing hidden evaluator data.
- Import isolation from tau2 and Smart Dispute.

Ordinary tests use small, non-networked provider fixtures. Live model runs and full provider evaluations are opt-in.

## Exit criteria

This subplan is complete when:

- `SOPBench.evaluate(agent)` executes at least one representative SOP-Bench task through the shared loop.
- The native evaluator produces the benchmark result from native ground truth and recorded tool activity.
- No hidden evaluation input appears in the request, workspace, agent report, log, or exception.
- Importing `evaluator` still succeeds without SOP-Bench installed.
- Existing core and tau2 tests remain unchanged and pass.
- Focused SOP-Bench tests pass.
- Representative outcomes, including failures, can be inspected through the shared per-case record and summary format.

## Out of scope

- SOP-Bench CLI integration.
- Reimplementation of SOP-Bench tool or evaluator semantics.
- Provider worker orchestration.
- Case-level concurrency in the shared bridge.
- Smart Dispute implementation.
