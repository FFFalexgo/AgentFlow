# Subplan 5: Smart Dispute Integration

Status: pending approved internal access; Subplans 1–2 implemented

Parent plan: [Evaluator Bridge Implementation Subplans](README.md)

Depends on: [Core evaluator and tau2](01_CORE_AND_TAU2.md), [Results persistence](02_RESULTS_PERSISTENCE.md), and approved internal access

## Goal

Implement Smart Dispute through the shared evaluator boundary while preserving proprietary-data controls and native evaluation behavior.

```python
from evaluator import AgentFlow
from benchmark.integrations.smart_dispute import SmartDisputeBenchmark

agent = AgentFlow(policy_graph_package, model=agent_model)
benchmark = SmartDisputeBenchmark(smart_dispute_config)
run = await benchmark.evaluate(agent)
```

## Scope

Benchmark integration (outside the core, in the approved internal environment):

```text
benchmark/integrations/smart_dispute/
```

Tests live with the integration:

```text
benchmark/integrations/smart_dispute/   # synthetic + approved internal tests
```

The implementation reuses the shared `src/evaluator` contracts and loop. It does not reproduce the existing Smart Dispute orchestration loop and adds no Smart Dispute code to `src/evaluator`.

## Entry checks

Before coding:

1. Use the completed shared contracts and per-case persistence API from Subplans 1–2.
2. Work only in the approved internal environment with authorized Smart Dispute components.
3. Identify the approved case loader, environment factory, tools, retrieval or workflow capabilities, simulator facilities, trajectory types, terminal rules, and evaluator.
4. Classify every case field as agent-visible, tool-internal, evaluator-only, credential, or prohibited from persistence.
5. Define non-sensitive test fixtures that exercise the integration shape without copying proprietary source data into the repository.

If approved components or data classifications are unavailable, stop. Do not infer proprietary schemas, rules, or evaluator behavior.

## Implementation tasks

Implement `SmartDisputeBenchmark` with its approved internal configuration retained directly.

`SmartDisputeBenchmark.cases` must:

- Enumerate only approved selected cases.
- Preserve provider ordering and configured repetitions.
- Avoid logging or serializing raw case content during selection.

`SmartDisputeBenchmark.task_id(case)` returns an approved stable source identifier or locator. The shared evaluator assigns each attempt's `execution_id`; the integration does not generate it.

`SmartDisputeBenchmark.prepare_case` must:

1. Select the approved agent-visible inputs for the attempt.
2. Create fresh native environment and simulator state for the case execution.
3. Retain proprietary evidence, evaluator assertions, privileged state, and credentials only in protected prepared-case state or provider-owned facilities.
4. Supply prepared-case text and documents from that projection; the shared evaluator constructs `AgentRequest`.
5. Wrap approved native tools, retrieval operations, workflows, and simulator facilities as case-scoped callable tools.
6. Preserve native input validation, authorization, errors, mutations, and synchronization.
7. Record only the native trajectory and final state required by the evaluator.
8. Call the approved internal evaluator without reproducing its rules.
9. Release case resources and provider clients during `close`.

The implementation must not serialize proprietary hidden state into execution workspaces, prompts, agent reports, ordinary logs, exceptions, test snapshots, or repository fixtures.

After evaluation, the caller uses `save_run_results(run, approved_output_dir, approved_provenance)` and optionally `save_summary` within approved storage. Supply original nonnegative source indices and optional trial numbers in every result's `native_ids`, including failures, before saving. The writer includes provenance in each record and copies report output, inline or artifact history, scores/components, artifact paths, and both sets of diagnostics; all of these must satisfy the existing data classification before writing. It performs no redaction. Native component interpretation remains in the integration. Do not add a separate writer, manifest, generic aggregate, or executor API change.

## Security and data-handling checks

- Requests contain only fields approved for agent visibility.
- Tool descriptions and schemas contain no internal credentials or hidden evaluator guidance.
- Tool results expose only provider-approved values.
- Exceptions are translated without embedding raw protected payloads.
- Agent reports contain sanitized tool-ledger entries.
- Debug logging is disabled or sanitized at the provider boundary.
- Temporary resources remain within approved storage and are cleaned up according to internal retention rules.
- Tests assert absence of representative protected field names and values from persisted evaluator artifacts.
- No proprietary data is committed to the repository.

## Shared-contract change rule

Do not generalize the core evaluator around confidential Smart Dispute details. Adapt benchmark-specific shapes inside the Smart Dispute integration under `benchmark/integrations/smart_dispute/`.

If the shared contract is insufficient, describe the requirement using a non-sensitive structural example, add a provider-neutral core test, and make the smallest contract change needed by more than the proprietary integration alone.

## Tests

The Smart Dispute integration tests (under `benchmark/integrations/smart_dispute/`) cover, with synthetic non-sensitive fixtures:

- Approved case selection.
- Fresh native state for every execution.
- Agent-visible projection allowlisting.
- Exclusion of evaluator-only and privileged values.
- Native tool, retrieval, workflow, and simulator invocation.
- Native mutation and trajectory recording.
- Approved evaluator invocation.
- Cleanup after success and failure.
- Sanitized reports and exceptions.
- Stable approved task identity and `execution_id` correlation across requests, reports, and scores.
- Shared per-case records and summary links preserve approved provenance, source index/trial, native scores/components, and failures while excluding prohibited values from every persisted field.
- Import isolation from tau2 and SOP-Bench.

Real internal component and model tests are opt-in, access-controlled, and executed only in the approved environment.

## Exit criteria

This subplan is complete when:

- `SmartDisputeBenchmark.evaluate(agent)` executes representative approved cases through the shared evaluator loop.
- The approved evaluator receives the required native trajectory and final state.
- Agent-visible input and output artifacts pass the internal leakage review.
- No proprietary data or credentials appear in repository fixtures, workspaces, reports, logs, or exceptions.
- Importing `evaluator` succeeds outside the internal Smart Dispute environment.
- Existing core and tau2 tests remain unchanged and pass.
- Focused synthetic and approved internal tests pass.
- Approved outcomes use the shared per-case record and summary format in approved storage; synthetic fixtures verify persistence offline.

## Out of scope

- Publication or redistribution of Smart Dispute data, policy, tools, or evaluator rules.
- Reimplementation of internal business rules.
- Changes to access-control or credential systems.
- A separate Smart Dispute execution framework.
- Case-level concurrency until provider isolation is explicitly verified.
