# Evaluator Status and Plans

Revised 2026-09-13 against the current working tree and retained local run artifacts. Start with [Current status](current_status.md) for the implemented baseline, verified outcomes, and limits of the evidence. Plans 01–03 are superseded.

| Document | Purpose | Current state |
|---|---|---|
| [Current status](current_status.md) | Implemented evaluator and evidence for both supported benchmarks | Shared lifecycle, registered Evaluator subclasses, agents, workers, retries, and persistence implemented |
| [04: SOP-Bench](04_SOP_BENCH.md) | Referral-abuse v2 acceptance and remaining evaluation work | One-case AgentFlow acceptance passed; 200-row run launched, completion unverified |
| [05: Smart Dispute](05_SMART_DISPUTE.md) | Integrate approved internal components through the existing contracts | Native components and access details still required |
| [Tau2 follow-ups](TAU2_FOLLOW_UPS.md) | Shared progress-write failure and benchmark-specific diagnoses | AgentFlow full splits and recovered baseline evaluated; reliability and behavioral issues remain open |

**Next work**

1. Establish the terminal state of the already-launched SOP-Bench batch and audit its saved attempts. Its last inspected progress snapshot is incomplete; do not start a replacement batch just because a plan previously said live acceptance was pending.
2. Address the observed shared progress-file publication failure before treating larger batches as reliable. The Tau2 baseline required four missing cases to be run again in two fresh directories. Recovery restored coverage but did not fix the failure mechanism.
3. Finish SOP-Bench evidence review, then verify the baseline on a development case before planning an AgentFlow-versus-baseline batch with explicit model, policy, budget, trial, and aggregation settings.
4. Resume Tau2 behavioral investigations as bounded experiments. Its recovered baseline comparison is available; a controlled architecture comparison remains separate work.
5. Proceed with Smart Dispute when its native source, scoring interfaces, permitted model access, and storage are known. It depends on the shared baseline, not on SOP-Bench completion.

These are planning priorities. This revision does not schedule model runs or implement runtime changes. Snapshot details and evidence limits are maintained in the linked plans; current usage and API documentation belong under `docs/`.

**Implementation boundaries**

- Benchmark implementations and tests stay under `benchmark/integrations/<name>/`; native source/data scope and adaptations are documented in the [dataset catalog](../../benchmark/dataset/catalog.md) and benchmark guides.
- Inherit `Benchmark.evaluate(agent)` for serial case execution and lifecycle ownership. Keep native tools, state, simulator behavior when required, and scoring in the benchmark.
- Inherit shared `Evaluator` for configuration validation, graph/model setup, batch workers, fresh retries, progress artifacts, and saved attempts. Declare native settings, groups, required model roles, and metrics on its subclass.
- Register the subclass in [benchmark/configs/benchmarks.toml](../../benchmark/configs/benchmarks.toml). The central `evaluator.cli` loads the selected registration; integrations do not extend its parser or add another runner.
- Reuse `ToolSession`, `ModelConversation`, and `ModelProvider` only for actual requirements. SOP-Bench needs an agent model; Tau2 currently declares agent, simulator, and judge roles.
- Keep public task inputs and tool evidence separate from private grading inputs. Preserve native score semantics, failure completeness, source identities, and all attempts.
- Distinguish implemented code, offline compatibility checks, live acceptance, and benchmark performance. Completed wrong answers, missing evaluations, fresh retries, and independent trials are different outcomes.

Reference: [CLI and subclass lifecycle](../../docs/evaluator/instructions.md), [case contracts](../../docs/evaluator/data-model.md), and [integration developer guide](../../docs/benchmarks/developing.md).
