# Evaluator Bridge Implementation Subplans

Status: shared core implemented; provider integrations pending

Design source: [AgentFlow Benchmark Bridge Design](AGENTFLOW_BENCHMARK_BRIDGE_DESIGN.md)

The general-purpose bridge core lives under `src/evaluator`; benchmark-specific integrations live outside it under `benchmark/integrations/<name>/`. The work is divided into three deliverable subplans so the shared boundary is proven by a real benchmark before additional integrations are added.

## Subplans

| Order | Subplan | Depends on | Exit result |
|---|---|---|---|
| 1 | [Core evaluator and tau2](01_CORE_AND_TAU2.md) | Existing executor | Complete for the agreed scope: core and lightweight tau2 integration implemented; Codex live runs completed five retail and five telecom fixtures with both AgentFlow and the DeepAgent baseline |
| 2 | [Results persistence](02_RESULTS_PERSISTENCE.md) | Subplan 1 | `save_run` writes one reviewable folder per benchmark run under `benchmark/results/` |
| 3 | [tau2 full native reward](03_TAU2_FULL_REWARD.md) | Subplan 1 | AgentFlow runs with necessary native tau2 components and direct scoring, including communication/NL and environment assertions; five retail and five telecom fixtures validate the integration |
| 4 | [SOP-Bench](04_SOP_BENCH.md) | Subplan 1 | `SOPBench.evaluate(agent)` works without a second execution loop |
| 5 | [Smart Dispute](05_SMART_DISPUTE.md) | Subplan 1 | `SmartDisputeBenchmark.evaluate(agent)` works in the approved internal environment |

Subplans 4 and 5 may proceed independently after Subplan 1 stabilizes the shared contracts.

## Shared implementation rules

- The consumer API is `await benchmark.evaluate(agent)`.
- The general-purpose core lives under `src/evaluator`; benchmark-specific integrations live under `benchmark/integrations/<name>/` and are never added to the core.
- The bridge runs the configured agent directly and does not call a benchmark-owned runner or orchestrator.
- Benchmark-native cases, tools, mutable state, simulators, trajectories, and evaluators remain authoritative.
- Only `AgentRequest` and case-scoped callable tools (`EvaluatorTool`) cross into agent execution.
- Gold data, hidden simulator objectives, credentials, and privileged state remain in the prepared case.
- One bridge-generated `run_id` correlates an `AgentReport` with a `BenchmarkResult`.
- Repeated cases receive fresh state and a new `run_id`.
- Benchmark-specific imports remain in their benchmark package.
- Benchmark integrations import the `src/evaluator` contracts; `src/evaluator` may import public executor APIs and must never import a benchmark integration; the executor must not import evaluator code.
- V1 is serial. Case-level concurrency is deferred until the serial implementation and isolation tests pass.
- Do not add registries, factories, adapter hierarchies, dependency-injection frameworks, or provider-neutral configuration schemas.

## Planned production files

General-purpose core (implemented):

```text
src/evaluator/
  __init__.py      # implemented
  contracts.py     # implemented
  tools.py         # implemented
  evaluate.py      # implemented
  agentflow.py     # implemented
```

Benchmark-specific integrations (outside the core):

```text
benchmark/integrations/
  tau2/            # implemented
  <sop_bench>/     # pending
  <smart_dispute>/ # pending
```

Each benchmark integration begins as one package. Split it only when its implemented code has more than one current responsibility that is clearer in separate files.

## Planned test files

Core tests under `tests/evaluator` (benchmark-integration tests live with their integration under `benchmark/integrations/<name>/`):

```text
tests/evaluator/
  test_evaluate.py
  test_agentflow.py
```

Ordinary tests are deterministic and offline. Tests requiring a benchmark package, model call, external service, or proprietary asset are opt-in and marked separately.

## Completion rule

The bridge is complete when all three benchmark classes use the same `Agent`, `PreparedCase`, and `Benchmark` contracts; importing `evaluator` does not import any benchmark package; each supported benchmark preserves native evaluation semantics; and focused offline tests pass.
