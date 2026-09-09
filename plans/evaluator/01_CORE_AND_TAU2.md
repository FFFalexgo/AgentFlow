# Subplan 1: Core Evaluator and tau2

Status: complete for the agreed scope (2026-09-09). The core and lightweight tau2 integration are implemented; real Codex runs completed all five retail and five telecom fixtures with both AgentFlow and the DeepAgent baseline.

All 20 cases completed in `runtime/tau2_codex_20260909_000041_152437`; the command exited successfully and saved histories and result records were verified. Live attachment interpretation and additional checklist tests are not required for this milestone. Native tau2 scoring remains in subplan 3.

Parent plan: [Evaluator Bridge Implementation Subplans](README.md)

## Goal

Implement the smallest complete evaluator bridge and prove it with tau2. This subplan delivers the shared contracts, the shared serial evaluation loop, the AgentFlow execution boundary, and one benchmark integration: a dependency-free tau2 layer. Full native tau2 reward, including environment assertions and native communication/NL scoring, is out of scope here and specified in [subplan 3](03_TAU2_FULL_REWARD.md). That subplan retains AgentFlow execution, reuses the necessary native tau2 components without its runner/orchestrator, and validates five retail and five telecom fixtures.

The public result is:

```python
from evaluator import AgentFlow
from benchmark.integrations.tau2 import Tau2Benchmark

agent = AgentFlow(policy_graph_package, model=agent_model)
benchmark = Tau2Benchmark(tau2_config, chat_model=customer_model)
run = await benchmark.evaluate(agent)
```

## Scope

General-purpose core files (under `src/evaluator`, benchmark-agnostic):

```text
src/evaluator/
  __init__.py      # implemented
  contracts.py     # implemented
  tools.py         # implemented
  evaluate.py      # implemented
  agentflow.py     # implemented
```

tau2 integration files (outside the core):

```text
benchmark/integrations/tau2/   # Tau2Benchmark / Tau2PreparedCase (implemented, dependency-free)
```

Core test files:

```text
tests/evaluator/
  test_evaluate.py
  test_agentflow.py
```

## Entry checks

Before coding:

1. Confirm the public executor construction path for `PolicyGraph`, `RunRequest`, `ExecutionWorkspace`, node execution, hooks, provider model cleanup, and final status collection.
2. Do not import private CLI helpers such as names beginning with an underscore.
3. Confirm the tau2 dataset layout used by the dependency-free layer: the per-domain `tasks.json` files and the user-simulator guidelines under `benchmark/dataset/tau2/`. The layer reads these directly and does not import the tau2 Python package. Native environment, tools, and evaluators are handled by [subplan 3](03_TAU2_FULL_REWARD.md).
4. Record any executor capability that cannot be reached through a public API as a blocker. Do not copy executor internals into `src/evaluator`.

## Phase 1: Shared contracts

Implement `src/evaluator/contracts.py` with only the current runtime boundary:

- `AgentRequest` containing `run_id`, request `text`, and request `documents` (each a `RequestDocumentSpec`). Benchmark-specific limits remain in the benchmark configuration and are enforced by its tools.
- The callable tool type. This lives in `src/evaluator/tools.py` as the `EvaluatorTool` dataclass (`name`, `description`, `func`, `args_schema`) with `build_base_tool` / `build_base_tools` converting to the executor's LangChain `BaseTool`. `contracts.py` re-exports it as `Tool`.
- `AgentReport` containing `run_id`, terminal `status`, terminal `output`, an `artifacts` mapping (for AgentFlow: `workspace`, `memory`, `history`), and `diagnostics`. The report references persisted artifacts instead of inlining usage, the tool trajectory, or errors, which consumers read from those artifacts. `read_output` falls back to the `memory` artifact when `output` is empty.
- `BenchmarkResult` containing `run_id`, `native_ids` (including any evaluator version), `score`, `score_components`, `terminal_reason`, and `diagnostics`.
- `BenchmarkRun` containing separate `benchmark_results` and `agent_reports` collections.
- `Agent`, `PreparedCase`, and `Benchmark` abstract base classes.

Use immutable typed models where data crosses module boundaries. Do not add a common benchmark configuration model or a universal native-case type; native cases are typed as `Any`.

Initial method behavior is:

- `Benchmark.cases` and `prepare_case` are synchronous abstract methods; `Benchmark.evaluate` is concrete and delegates to the shared loop.
- `PreparedCase.evaluate` is a synchronous abstract method; `close` defaults to a no-op.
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

V1 executes cases serially. It does not retry a failed case in place. A configured repeat is enumerated as another native case execution, receives fresh state, and receives a new `run_id`.

Failure records must distinguish preparation, agent execution, provider evaluation, and cleanup failures. A cleanup failure must not replace the primary failure.

## Phase 3: AgentFlow boundary

Implement `src/evaluator/agentflow.py` as the only evaluator-to-executor adapter:

- Accept an existing validated policy graph package and agent model configuration (`model`, optional `model_id`, `hook_model`, `tracking`, and `workspace_store_root`).
- Convert `AgentRequest` into the executor's existing `RunRequest` and request-document types.
- Create one isolated `ExecutionWorkspace` per `run_id`.
- Supply the prepared case tools through an explicit executor boundary (`build_base_tools` into the executor's `additional_tool_list`) without monkeypatching module functions.
- Run the existing execution coordinator through public APIs.
- Release the shared model client(s) once per run via `aclose()` / async-context-manager support, not per case. For a Bedrock (`boto3`) client this is effectively a no-op.
- Convert workspace status and output into `AgentReport`, referencing the persisted `workspace`, `memory`, and `history` artifacts.
- Keep provider-native state and evaluator inputs outside the workspace and report.

If the executor does not currently accept case-scoped tools through a public boundary, stop and update the design decision before implementation. Do not add benchmark-specific behavior to `src/executor` as a workaround.

## Phase 4: tau2 prepared case (dependency-free)

Implement the tau2 integration under `benchmark/integrations/tau2/` as a dependency-free layer that inherits `Benchmark` and `PreparedCase`. It reads task cases directly from the tracked tau2 dataset JSON (not the tau2 Python package) and drives the customer side with an injected chat model.

`Tau2Benchmark.cases` must:

- Retain the `Tau2Config` (domain, optional task ids, trials, dataset root, ask limit).
- Load the selected domain tasks from `benchmark/dataset/tau2/.../tasks.json` via the local dataset reader.
- Expand configured repetitions deterministically into one `Tau2Case` per `(task, trial)`.
- Reject unknown or duplicate task ids.

`Tau2Benchmark.prepare_case` must:

1. Build a per-case `UserSimulator` over the injected chat model using the task instructions.
2. Derive a stable `run_id` (`domain:task:trialN`).
3. Expose the simulator as the case-scoped `ask_customer` tool, bounded by `max_ask_customer`.
4. Build the `AgentRequest` from the simulator's opening message. Keep the ask limit in `Tau2Config` and enforce it inside `ask_customer`.
5. Score in `evaluate` by checking the task's `communicate_info` against the agent's final output, reporting per-component sub-scores and a `terminal_reason` (`user_stop` vs `agent_stop`).

This layer intentionally does not build a tau2 environment, wrap native database tools, record a native tool trajectory, or run tau2's DB / ACTION / NL_ASSERTION evaluators. Those, and the resulting full native reward, are specified in [subplan 3](03_TAU2_FULL_REWARD.md).

Keep the layer free of the experiment-only mechanisms found on `origin/feat/tau2`:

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

Do not import any benchmark integration from `evaluator.__init__`. A user imports `Tau2Benchmark` explicitly from `benchmark.integrations.tau2` so the core evaluator remains importable when tau2 is unavailable.

## Tests

`tests/evaluator/test_evaluate.py` covers:

- Successful fake-provider execution.
- `run_id` correlation.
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
- Provider model cleanup via `aclose` / async context manager.
- No provider hidden state in workspace request data or `AgentReport`.

The tau2 integration tests (under `benchmark/integrations/tau2/`) cover, offline with a fake chat model and a fake agent (no network, no tau2 package):

- Dataset task selection and configured repetition in deterministic order.
- Unknown or duplicate task ids rejected.
- Fresh per-case simulator state.
- `ask_customer` turn limit and stop behavior.
- `communicate_info` scoring and `terminal_reason` (`user_stop` vs `agent_stop`).
- `run_id` correlation through the shared loop.

Native environment tools, native tool-call/result trajectory fidelity, and the DB / ACTION / NL_ASSERTION evaluators are covered by [subplan 3](03_TAU2_FULL_REWARD.md).

Model-backed tests (real AgentFlow × tau2) are opt-in. Ordinary tests use small fakes and fixtures and perform no network calls.

## Exit criteria

This subplan is complete when:

- `Tau2Benchmark.evaluate(agent)` runs representative dataset cases through the shared `evaluate` loop, offline with a fake agent and fake chat model, and (opt-in) end-to-end with a real AgentFlow and model.
- The dependency-free layer produces a `BenchmarkResult` per case from `communicate_info` scoring, with `run_id` correlation between agent and benchmark records.
- A fake baseline uses the same prepared-case path.
- Importing `evaluator` succeeds without the tau2 dataset or package present.
- Focused offline evaluator and tau2-layer tests pass.
- The `src/evaluator` core contains no benchmark-specific code; the tau2 integration lives under `benchmark/integrations/tau2/`.

Full native tau2 reward is not required here; it is the exit condition of [subplan 3](03_TAU2_FULL_REWARD.md). The light `communicate_info` result here demonstrates the bridge and must not be reported as native task success.

## Out of scope

- Full native tau2 reward (DB, action, NL-assertion), native environment tools, and trajectory recording, specified in [subplan 3](03_TAU2_FULL_REWARD.md).
- SOP-Bench and Smart Dispute implementation.
- Case-level concurrency.
- Durable execution or in-place retry.
- A bridge CLI. Benchmark results persistence is specified in [subplan 2](02_RESULTS_PERSISTENCE.md).
- Provider registries and automatic benchmark discovery.
- Changes to policy graph generation.
