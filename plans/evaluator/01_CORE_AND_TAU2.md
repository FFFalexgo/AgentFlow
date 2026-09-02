# Subplan 1: Core Evaluator and tau2

Status: planned

Parent plan: [Evaluator Bridge Implementation Subplans](README.md)

## Goal

Implement the smallest complete evaluator bridge and prove it with tau2. This subplan delivers the shared contracts, the shared serial evaluation loop, the AgentFlow execution boundary, and one production benchmark integration.

The public result is:

```python
from evaluator import AgentFlow
from evaluator.tau2 import Tau2Benchmark

agent = AgentFlow(policy_graph_package, model=agent_model)
benchmark = Tau2Benchmark(tau2_config)
run = await benchmark.evaluate(agent)
```

## Scope

Production files:

```text
src/evaluator/
  __init__.py
  contracts.py
  evaluate.py
  agentflow.py
  tau2.py
```

Test files:

```text
tests/evaluator/
  test_evaluate.py
  test_agentflow.py
  test_tau2.py
```

No production bridge changes are made outside `src/evaluator`.

## Entry checks

Before coding:

1. Confirm the public executor construction path for `PolicyGraph`, `RunRequest`, `ExecutionWorkspace`, node execution, hooks, provider model cleanup, and final status collection.
2. Do not import private CLI helpers such as names beginning with an underscore.
3. Confirm the tau2 version and the native APIs used for task loading, environment construction, initial-state application, tool schemas, user simulation, trajectory messages, and evaluation.
4. Record any executor capability that cannot be reached through a public API as a blocker. Do not copy executor internals into `src/evaluator`.

## Phase 1: Shared contracts

Implement `src/evaluator/contracts.py` with only the current runtime boundary:

- `AgentRequest` containing `case_run_id`, request text, request documents, and explicitly agent-visible limits.
- A callable tool type compatible with the existing executor tool boundary.
- `AgentReport` containing `case_run_id`, terminal status, terminal output, usage, tool ledger, errors, and optional graph diagnostics.
- `BenchmarkResult` containing `case_run_id`, provider-native identifiers, score, reward components, evaluator version, terminal reason, and diagnostics.
- `BenchmarkRun` containing separate `benchmark_results` and `agent_reports` collections.
- `Agent`, `PreparedCase`, and `BenchmarkProvider` protocols.

Use immutable typed models where data crosses module boundaries. Do not add a common benchmark configuration model or a universal native-case type.

Initial method behavior is:

- `BenchmarkProvider.cases` and `prepare_case` are synchronous.
- `PreparedCase.evaluate` and `close` are synchronous.
- `Agent.run` and the shared `evaluate` operation are asynchronous.
- A later provider may justify async provider methods, but V1 does not add dual sync and async interfaces in advance.

## Phase 2: Shared evaluation loop

Implement `src/evaluator/evaluate.py`:

1. Enumerate native cases in provider order.
2. Prepare one isolated case.
3. Run the configured agent with the prepared request and tools.
4. Evaluate the resulting `AgentReport` through the prepared case.
5. Record the separate agent and benchmark records.
6. Close the prepared case in all outcomes.
7. Return one `BenchmarkRun` preserving deterministic input order.

V1 executes cases serially. It does not retry a failed case in place. A configured repeat is enumerated as another native case execution, receives fresh state, and receives a new `case_run_id`.

Failure records must distinguish preparation, agent execution, provider evaluation, and cleanup failures. A cleanup failure must not replace the primary failure.

## Phase 3: AgentFlow boundary

Implement `src/evaluator/agentflow.py` as the only evaluator-to-executor adapter:

- Accept an existing validated policy graph package and agent model configuration.
- Convert `AgentRequest` into the executor's existing `RunRequest` and request-document types.
- Create one isolated `ExecutionWorkspace` per `case_run_id`.
- Supply the prepared case tools through an explicit executor boundary without monkeypatching module functions.
- Run the existing execution coordinator through public APIs.
- Close provider model resources after success or failure.
- Convert workspace status, output, history, usage, tool activity, and errors into `AgentReport`.
- Keep provider-native state and evaluator inputs outside the workspace and report.

If the executor does not currently accept case-scoped tools through a public boundary, stop and update the design decision before implementation. Do not add benchmark-specific behavior to `src/executor` as a workaround.

## Phase 4: tau2 prepared case

Implement `src/evaluator/tau2.py` with `Tau2Benchmark` and one small stateful prepared-case implementation.

`Tau2Benchmark.cases` must:

- Retain tau2-native configuration.
- Load the selected domain tasks through tau2 APIs.
- Expand configured repetitions deterministically.
- Reject invalid or duplicate task selections according to the integration contract.

`Tau2Benchmark.prepare_case` must:

1. Create a fresh tau2 environment.
2. Apply the task's declared initial state and message history.
3. Create a bridge `case_run_id`.
4. Wrap each native environment tool using its authoritative schema and implementation.
5. Record native assistant tool-call and tool-result messages around every tool invocation.
6. Create the tau2 user simulator with the configured user model and seed.
7. Expose the simulator as the case-scoped `ask_customer` tool.
8. Build the `AgentRequest` from the initial user-visible input and allowed documents.
9. Retain native mutable state, conversations, trajectories, gold criteria, and evaluators only inside the prepared case.

The prepared case evaluator must call tau2's native environment and action evaluators using the recorded native trajectory and final environment state. It must not reproduce tau2 reward logic.

The implementation must remove the experiment-only mechanisms found on `origin/feat/tau2`:

- Hardcoded sibling-repository paths.
- `sys.path` mutation.
- Module-level domain configuration.
- Monkeypatching executor functions and classes.
- Global cost sinks.
- Benchmark-specific output-writing loops.
- Duplicated Retail and Telecom runners.
- Imports of private executor CLI helpers.

Retail and Telecom differences belong in plain case-preparation data or small native wrappers, not separate orchestration implementations.

## Phase 5: Package exports

Implement `src/evaluator/__init__.py` with stable core exports needed by consumers, including `AgentFlow` and result contracts.

Do not import `evaluator.tau2` from `evaluator.__init__`. A user imports `Tau2Benchmark` explicitly so the core evaluator remains importable when tau2 is unavailable.

## Tests

`tests/evaluator/test_evaluate.py` covers:

- Successful fake-provider execution.
- `case_run_id` correlation.
- Deterministic result ordering.
- Fresh state for repeated cases.
- Preparation failure.
- Agent failure.
- Provider-evaluation failure.
- Cleanup after success and failure.
- Cleanup failure without loss of the primary error.
- Baseline compatibility through a small fake `Agent`.

`tests/evaluator/test_agentflow.py` covers:

- Request and document conversion.
- Case-scoped tool availability.
- Isolated workspace creation.
- Executor terminal-status mapping.
- Usage, history, and error mapping.
- Provider model cleanup.
- No provider hidden state in workspace request data or `AgentReport`.

`tests/evaluator/test_tau2.py` covers:

- Native task selection and configured repetition.
- Fresh environment and simulator state.
- Initial-state application.
- Native tool-schema preservation.
- Native tool-call and result trajectory fidelity.
- `ask_customer` state, tool use, stop behavior, and limits.
- Native environment and action evaluator invocation.
- Retail and Telecom through the same integration path.
- No mutation of executor modules or process import paths.

Provider-package and model-backed tests are opt-in. Ordinary tests use small fakes and fixtures and perform no network calls.

## Exit criteria

This subplan is complete when:

- `Tau2Benchmark.evaluate(agent)` completes representative Retail and Telecom cases through the shared `evaluate` loop.
- The tau2 native evaluators receive replayable native trajectories and fresh final environment state.
- Agent and benchmark results correlate through one `case_run_id`.
- A fake baseline uses the same prepared-case path.
- Importing `evaluator` succeeds without tau2 installed.
- Focused offline evaluator tests pass.
- No bridge production code exists outside `src/evaluator`.

## Out of scope

- SOP-Bench and Smart Dispute implementation.
- Case-level concurrency.
- Durable execution or in-place retry.
- A bridge CLI or output-file format.
- Provider registries and automatic benchmark discovery.
- Changes to policy graph generation.
