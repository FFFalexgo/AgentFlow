# Evaluator Status and Plans

Start with [Current status](current_status.md) for the implemented evaluator, Tau2 integration, and remaining limitations. It replaces plans 01–03, whose implementation instructions no longer describe the code.

| Document | Purpose | Status |
|---|---|---|
| [Current status](current_status.md) | Code-backed baseline and latest live evidence | Updated 2026-09-12 |
| [04: SOP-Bench](04_SOP_BENCH.md) | Next integration through the current shared contracts and batch CLI | Next priority; native source/API discovery pending |
| [05: Smart Dispute](05_SMART_DISPUTE.md) | Integrate approved internal components through the same contracts | Native components and access details pending |
| [Tau2 follow-ups](TAU2_FOLLOW_UPS.md) | Track diagnosed agent, simulator, and reference issues | Deferred separately; does not block SOP-Bench |

Plans 04 and 05 each depend on the current baseline. Smart Dispute does not require SOP-Bench to be completed first. The [original bridge design](AGENTFLOW_BENCHMARK_BRIDGE_DESIGN.md) remains historical rationale; it is not the current API or implementation checklist.

Next step: establish SOP-Bench's actual source, tools, and scoring interface, implement one native case, then run it through the existing batch command. Do not spend this integration step changing Tau2 prompts, increasing budgets, or extending executor behavior.

## Rules for the remaining integrations

- Keep benchmark implementation and tests under `benchmark/integrations/<name>/`, with benchmark documentation under `docs/benchmarks/<name>/`.
- Reuse native task data, executable tools, and scoring where available. Establish the source reuse boundary before coding; do not copy Tau2's domain assumptions or rebuild a benchmark runtime.
- Inherit `Benchmark.evaluate(agent)`. Use the existing identity, initialization, finalization, cleanup, tool, and persistence APIs described in the current status.
- Supply models from the caller. Use the existing `ModelProvider` when useful; add no benchmark-specific provider selection.
- Reuse `benchmark.experiments` for configuration, workers, retries, progress, and saved attempts. Add the new benchmark's selection to that command rather than writing another batch or monitoring script.
- Start with one representative native case and the smallest integration that executes and scores it. Add modules or shared behavior only for demonstrated responsibilities.
- Keep agent-visible inputs separate from private grading inputs. Native state stays with the case; the shared evaluator has no benchmark imports.
- Save outcomes through the existing writer with source/model/graph provenance. Numeric source indices and trial numbers are optional.
- Record unresolved native API requirements explicitly. Synthetic fixtures and historical run reports do not establish that a new integration works.

Shared API documentation: [Evaluator](../../docs/evaluator/README.md), [contracts](../../docs/evaluator/data-model.md), and [module reference](../../docs/evaluator/module-reference.md).
