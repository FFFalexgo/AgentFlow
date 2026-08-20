# Project documentation

## Executor

The current `src/executor` implementation is documented in the [executor documentation index](executor/README.md).

| Document | Contents |
| --- | --- |
| [High-level architecture](executor/architecture.md) | Components, execution lifecycle, resume behavior, workspace layout, and trust boundaries. |
| [Data model and graph relationships](executor/data-model.md) | JSON and Python contracts, entity connections, topology rules, and history consistency. |
| [Module and script reference](executor/module-reference.md) | Per-file classes, functions, responsibilities, inputs, outputs, and usage. |
| [Lifecycle hooks](executor/hooks-design.md) | Overlay schema and node-like Python lifecycle-hook contract. |
| [AI providers](ai-provider/README.md) | Codex app-server and OpenRouter authentication, configuration, and trust boundaries. |

## Benchmarks

| Document | Contents |
| --- | --- |
| [Referral Abuse Detection Hard baseline](referral-abuse-hard-baseline.md) | Minimal no-memory/no-skill SOP-Bench run on the first five hard referral-abuse tasks. |
| [Dangerous Goods validity notice](dangerous-goods-benchmark-invalid.md) | **UNUSABLE:** the original SOP omits evaluated thresholds, while the minimally patched 20-task prefix is saturated for Luna Function Calling. |
| [Benchmark task checkpoints](benchmark-checkpoints.md) | Per-task durable results, interruption behavior, and resume semantics for all SOP-Bench runners. |
| [Dispute happy-path online experiment](dispute-happy-path-experiment.md) | Incremental typed-graph versus raw-policy replay with shared stateful mock APIs. |
