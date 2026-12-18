# Benchmark integrations

Benchmark-specific code lives outside `src/evaluator`. Users register their `Evaluator` subclasses in [benchmark/configs/benchmarks.toml](../../benchmark/configs/benchmarks.toml). The central command imports only the selected subclass.

```text
benchmark/
  dataset/tau2/       # native source/data, allowlisted in .gitignore
  dataset/sop-bench/  # native referral-abuse tools/data/parser
  integrations/
    tau2/
      evaluator.py   # native settings, selections, policies, judge preflight
      provider.py    # native Benchmark and prepared cases
      tests/
    sop_bench/
      evaluator.py   # native settings and selections
      provider.py    # native Benchmark and prepared cases
      tests/
```

The shared [Evaluator](../../src/evaluator/evaluator.py) validates common configuration and owns graphs, model setup, agents, workers, retries, progress, and saved attempts. The [command](../../src/evaluator/cli.py) reads TOML, loads the registered class, and calls its lifecycle. Adding a benchmark needs no central parser or dispatch edits. See the [subclass contract](../../docs/evaluator/instructions.md) and [development guide](../../docs/benchmarks/developing.md).

Each subclass's `prepare()` returns native `EvaluationGroup` selections with fresh benchmark constructors, baseline policies, and provenance. Optional `preflight()` performs a native model probe. Native `Benchmark` and `PreparedCase` implementations continue to supply task identity, visible inputs/tools, and scoring. The existing serial loop owns each case's opening, finalization, and cleanup.

Interactive cases can use shared `ToolSession` and `ModelConversation` helpers for tool recording and model response loops. Domain state, synchronization, prompts, permissions, and scoring stay in the integration.

[Tau2Evaluator](tau2/evaluator.py) supports caller-selected retail/telecom tasks, public policies, and a separate NL judge probe. Tests own their selections. Graphs live under `benchmark/graph/tau2/<domain>/package`; see [Tau2 usage and adaptations](../../docs/benchmarks/tau2/README.md).

[SOPBenchEvaluator](sop_bench/evaluator.py) supports 200 referral-abuse v2 rows and requires only an agent model. Its graph lives under `benchmark/graph/sop_bench/referral_abuse_detection_v2/package`; the checked-in config selects one development case. See [SOP-Bench usage and adaptations](../../docs/benchmarks/sop_bench/README.md).

[BankingEvaluator](tau_banking/evaluator.py) runs the [Banking knowledge suite](../../docs/benchmarks/tau_banking/README.md) under `tau_banking`. The existing `tau2` registration continues to handle retail and telecom.

[CrmEvaluator](crm/evaluator.py) runs [CRM-Agent-Bench](../../docs/benchmarks/crm/README.md) under `crm`. Each CRM domain has its own policy and controller.

Both integrations use AgentFlow's standard evaluator CLI and per-task lifecycle. [Frozen schedules](../../docs/benchmarks/scheduled-runs.md) supply the task handles, controllers and native roles. The shared protocol handles process isolation, retrieval and result export. Each benchmark owns its own inventory, tools, simulator and grader.

## Offline checks

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evaluator benchmark/integrations -q --show-capture=no
```

These tests use scripted agents/models and make no network calls. Shared CLI dry runs, lifecycle checks, report readers, result output, and scripted-model support live under `tests/evaluator/`. Benchmark tests cover native selection, scoring, privacy, state isolation, and cleanup. Add shared CLI cases as parameter rows in `tests/evaluator/test_evaluator.py`; test report parsing in `tests/evaluator/test_results.py`.
