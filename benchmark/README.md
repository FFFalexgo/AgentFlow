# Benchmark development and experiments

Start with the [benchmark developer guide](../docs/benchmarks/developing.md). It explains what to implement for a new dataset, which evaluator capabilities to reuse, how to expose native tools and scores, and how to compare AgentFlow with the baseline through the shared experiment runner.

| Need | Documentation |
|---|---|
| Build a new benchmark integration | [Developer guide](../docs/benchmarks/developing.md) |
| Run, configure, and monitor batches | [Evaluator instructions](../docs/evaluator/instructions.md) |
| Understand the shared bridge contracts | [Evaluator API](../docs/evaluator/module-reference.md) |
| Inspect an existing integration | [Tau2](../docs/benchmarks/tau2/README.md) |

Dataset-specific implementation belongs in `benchmark/integrations/<name>/`. Each integration supplies an `Evaluator` subclass registered in `benchmark/configs/benchmarks.toml`. The shared evaluator owns batch execution; run its CLI with `.\.venv\Scripts\python.exe -m evaluator.cli --config PATH_TO_CONFIG` after setting `PYTHONPATH=src`. See the [evaluator instructions](../docs/evaluator/instructions.md) for configuration and commands.
