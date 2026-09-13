# Benchmark development and experiments

Start with the [benchmark developer guide](../docs/benchmarks/developing.md). It explains what to implement for a new dataset, which evaluator capabilities to reuse, how to expose native tools and scores, and how to compare AgentFlow with the baseline through the shared experiment runner.

| Need | Documentation |
|---|---|
| Build a new benchmark integration | [Developer guide](../docs/benchmarks/developing.md) |
| Run, configure, and monitor batches | [Batch experiments](../docs/benchmarks/experiments.md) |
| Understand the shared bridge contracts | [Evaluator API](../docs/evaluator/module-reference.md) |
| Inspect an existing integration | [Tau2](../docs/benchmarks/tau2/README.md) |

Dataset-specific implementation belongs in `benchmark/integrations/<name>/`. The shared `benchmark/experiments.py` owns batch execution. Add dataset selection and configuration once per integration; subsequent experiments should use configuration and CLI flags.
