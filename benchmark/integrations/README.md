# Benchmark integrations

Benchmark-specific implementations live outside `src/evaluator`. The shared evaluator is general purpose and never imports benchmark code.

## Layout

```text
benchmark/
  experiments.py      # shared benchmark scheduling, agent selection, and persistence
  dataset/tau2/       # required original source and data, allowlisted in .gitignore
  integrations/
    tau2/             # task loading, native tools/state, customer simulation, scoring
      experiments.py  # prepare caller-selected tau2 tasks and judge preflight
      tests/          # dataset, provider, scoring, and tool checks
```

An integration subclasses `Benchmark` to supply cases, task identity, and prepared cases. Its `PreparedCase` exposes visible text/documents/tools and implements scoring. The shared loop owns opening, finalization, and cleanup; see the [evaluator contracts](../../docs/evaluator/module-reference.md).

For interactions, a case can own a shared `ToolSession` from `evaluator.tools` and a `ModelConversation` from `evaluator.interaction`. These handle role-specific tool dispatch/recording and the model response loop. Supply native prompts, role permissions, domain functions with their synchronization/error rules, and any termination check. Benchmarks that already own suitable native execution/evidence can keep it; neither helper is required by the lifecycle contract.

`benchmark.experiments.run(groups, provider, output_dir, ...)` accepts named groups of ordinary functions. Each function receives private role models and returns a fresh `Benchmark` configured with its native cases. One worker pool schedules functions across groups; each benchmark uses the existing serial evaluator. The runner handles AgentFlow/baseline selection, model lifetime, fresh retries, progress, ordered results, and persistence. It requires only an agent model; select `ModelProvider(roles=("agent",))` when a benchmark needs no other roles. Graphs and optional provenance are keyed by group. The Python runner imports no benchmark integration and leaves native scoring to the benchmark. CLI dispatch selects an integration to prepare its task factories; see [batch commands and configuration](../../docs/benchmarks/experiments.md).

Tau2's `integrations/tau2/experiments.py` supplies task constructors and provenance through `prepare()` and performs its judge preflight before calling the shared runner. Callers choose domains, splits, task IDs, and trials through `Tau2Config`; there is no fixed acceptance batch. Tests define their own case selections. Each domain's authoritative graph package lives under `benchmark/graph/tau2/<domain>/package/`. The integration accepts caller-owned models; model configuration and cleanup use the evaluator's existing `ModelProvider` service.

See [tau2 usage, source adaptations, and experiments](../../docs/benchmarks/tau2/README.md) for configuration, required source/data, and live acceptance. Required original domain code and databases are tracked alongside tasks; do not replace them with an unadapted upstream checkout.

## Offline checks

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evaluator benchmark/integrations/tau2/tests -q --show-capture=no
```

This command does not make model or network calls. Scripted native tests exercise the same benchmark path as real experiments.
