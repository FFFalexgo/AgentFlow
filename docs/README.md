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

## Evaluator

The current `src/evaluator` implementation is documented in the [evaluator documentation index](evaluator/README.md).

| Document | Contents |
| --- | --- |
| [Architecture](evaluator/architecture.md) | Benchmark/agent boundaries, execution lifecycle, conversation history, failures, and persistence. |
| [Data model](evaluator/data-model.md) | Requests, tools, reports, scores, identity, provenance, and saved results. |
| [Module reference](evaluator/module-reference.md) | Shared evaluator classes, functions, and lifecycle contracts. |
| [Instructions](evaluator/instructions.md) | Benchmark registration, configuration, execution, and monitoring. |

## Paper ideas

| Document | Contents |
| --- | --- |
| [AgentFlow paper strategy](paper-ideas/agentflow-paper-strategy.md) | Publication positioning, core contribution, evidence gaps, experiment design, and related-work risks. |
| [AgentFlow and Graph Engineering deck](paper-ideas/decks/index.html) | Chinese HTML deck; the same directory also contains the English edition. |
