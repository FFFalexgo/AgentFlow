# Evaluator Status and Plans

Start with [Current status](current_status.md) for the implemented evaluator, Tau2 integration, and remaining limitations. It replaces plans 01–03, whose implementation instructions no longer describe the code.

| Document | Purpose | Status |
|---|---|---|
| [Current status](current_status.md) | Code-backed baseline for further development | Source inspected 2026-09-11 |
| [04: SOP-Bench](04_SOP_BENCH.md) | Add a second benchmark through the current shared contracts | Native source/API discovery pending |
| [05: Smart Dispute](05_SMART_DISPUTE.md) | Integrate approved internal components through the same contracts | Native components and access details pending |

Plans 04 and 05 each depend on the current baseline. Smart Dispute does not require SOP-Bench to be completed first. The [original bridge design](AGENTFLOW_BENCHMARK_BRIDGE_DESIGN.md) remains historical rationale; it is not the current API or implementation checklist.

## Rules for the remaining integrations

- Keep benchmark implementation and tests under `benchmark/integrations/<name>/`, with benchmark documentation under `docs/benchmarks/<name>/`.
- Reuse native task data, executable tools, and scoring where available. Establish the source reuse boundary before coding; do not copy Tau2's domain assumptions or rebuild a benchmark runtime.
- Inherit `Benchmark.evaluate(agent)`. Use the existing identity, initialization, finalization, cleanup, tool, and persistence APIs described in the current status.
- Supply models from the caller. Use the existing `ModelProvider` when useful; add no benchmark-specific provider selection.
- Start with one representative native case and the smallest integration that executes and scores it. Add modules or shared behavior only for demonstrated responsibilities.
- Keep agent-visible inputs separate from private grading inputs. Native state stays with the case; the shared evaluator has no benchmark imports.
- Save outcomes through the existing writer with source/model/graph provenance. Numeric source indices and trial numbers are optional.
- Record unresolved native API requirements explicitly. Synthetic fixtures and historical run reports do not establish that a new integration works.

Shared API documentation: [Evaluator](../../docs/evaluator/README.md), [contracts](../../docs/evaluator/data-model.md), and [module reference](../../docs/evaluator/module-reference.md).
