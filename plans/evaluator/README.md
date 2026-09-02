# Evaluator Bridge Implementation Subplans

Status: planned

Design source: [AgentFlow Benchmark Bridge Design](AGENTFLOW_BENCHMARK_BRIDGE_DESIGN.md)

All production bridge code is implemented under `src/evaluator`. The work is divided into three deliverable subplans so the shared boundary is proven by a real benchmark before additional provider integrations are added.

## Subplans

| Order | Subplan | Depends on | Exit result |
|---|---|---|---|
| 1 | [Core evaluator and tau2](01_CORE_AND_TAU2.md) | Existing executor | `Tau2Benchmark.evaluate(agent)` works through the shared bridge |
| 2 | [SOP-Bench](02_SOP_BENCH.md) | Subplan 1 | `SOPBench.evaluate(agent)` works without a second execution loop |
| 3 | [Smart Dispute](03_SMART_DISPUTE.md) | Subplan 1 | `SmartDisputeBenchmark.evaluate(agent)` works in the approved internal environment |

Subplans 2 and 3 may proceed independently after Subplan 1 stabilizes the shared contracts.

## Shared implementation rules

- The consumer API is `await benchmark.evaluate(agent)`.
- All production files belong under `src/evaluator`.
- The bridge runs the configured agent directly and does not call a benchmark-owned runner or orchestrator.
- Benchmark-native cases, tools, mutable state, simulators, trajectories, and evaluators remain authoritative.
- Only `AgentRequest` and case-scoped callable tools cross into agent execution.
- Gold data, hidden simulator objectives, credentials, and privileged state remain in the prepared case.
- One bridge-generated `case_run_id` correlates an `AgentReport` with a `BenchmarkResult`.
- Repeated cases receive fresh state and a new `case_run_id`.
- Provider-specific imports remain in their provider module.
- `src/evaluator` may import public executor APIs. The executor must not import evaluator code.
- V1 is serial. Case-level concurrency is deferred until the serial implementation and isolation tests pass.
- Do not add registries, factories, adapter hierarchies, dependency-injection frameworks, or provider-neutral configuration schemas.

## Planned production files

```text
src/evaluator/
  __init__.py
  contracts.py
  evaluate.py
  agentflow.py
  tau2.py
  sop_bench.py
  smart_dispute.py
```

Provider integrations begin as one module each. Split a provider module only when its implemented code has more than one current responsibility that is clearer in separate files.

## Planned test files

```text
tests/evaluator/
  test_evaluate.py
  test_agentflow.py
  test_tau2.py
  test_sop_bench.py
  test_smart_dispute.py
```

Ordinary tests are deterministic and offline. Tests requiring a provider package, model call, external service, or proprietary asset are opt-in and marked separately.

## Completion rule

The bridge is complete when all three benchmark classes use the same `Agent`, `PreparedCase`, and `evaluate` contracts; importing `evaluator` does not import unavailable provider packages; each supported benchmark preserves native evaluation semantics; and focused offline tests pass.
