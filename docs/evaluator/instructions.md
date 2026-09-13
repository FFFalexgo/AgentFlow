# Evaluator instructions

Use `evaluator.cli` to validate configuration, run registered benchmarks, and inspect progress. The shared [Evaluator](../../src/evaluator/evaluator.py) owns model setup, graph loading, workers, retries, and result saving. Benchmark subclasses prepare native datasets and scoring; they do not modify the CLI parser.

## Run a configured benchmark

From the project root, list registrations and validate the existing one-case SOP-Bench configuration:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m evaluator.cli --list-benchmarks
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/sop_bench.toml --dry-run
```

`--dry-run` validates settings, selected tasks, and graphs without opening model clients or writing run artifacts. To execute the selected case using the configured provider and model:

```powershell
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/sop_bench.toml
```

The CLI prints the output directory. Inspect that run from another terminal with `python -m evaluator.cli --status PATH_TO_RUN`. Status reads saved progress without loading a registry, benchmark, or model. See the [benchmark developer guide](../benchmarks/developing.md#7-run-agentflow-versus-baseline) for task-selection examples and architecture comparisons.

Use `--progress-interval SECONDS` to change the console summary interval from its default of 120 seconds. This option belongs to the CLI and is not an `EvaluatorConfig` field, a run TOML setting, or a `--set` override. It does not change when the evaluator saves progress.

## Configuration files

| File | Purpose |
|---|---|
| [benchmark/configs/benchmarks.toml](../../benchmark/configs/benchmarks.toml) | Maps benchmark names to importable Evaluator subclasses |
| [benchmark/configs/sop_bench.toml](../../benchmark/configs/sop_bench.toml), [tau2.toml](../../benchmark/configs/tau2.toml) | Selects a benchmark, tasks, models, directories, and execution limits for a run |
| [config/agents.toml](../../config/agents.toml) | Supplies provider/model defaults when the run configuration omits them |

Choose a run configuration with `--config PATH`. Its `benchmark` field selects the registered class; `--benchmark NAME` overrides that selection. Use `--registry PATH`, or `registry = "PATH"` in the run TOML, for a different registry. `provider_config` selects another provider-defaults file. Relative paths resolve from the working directory.

To register an existing subclass, add a table to the registry:

```toml
[my_benchmark]
evaluator = "benchmark.integrations.my_benchmark.evaluator:MyEvaluator"
```

The named class must already exist and inherit `Evaluator`. Reading or listing registrations imports no benchmark code; executing a selection imports its registered module. The registry is trusted user configuration. See the [subclass contract](#subclass-contract) to implement a new integration.

## Settings

`EvaluatorConfig` is a Pydantic model. Unknown fields, invalid limits, duplicate selections, and conflicting task selectors fail explicitly. Subclasses may add native fields and validators or narrow allowed values, such as supporting only the baseline architecture.

| Shared fields | Purpose |
|---|---|
| `benchmark` | Registered name and automatic output-directory prefix |
| `provider`, `provider_config`, `models`, `reasoning_effort` | Existing model service configuration; model IDs keyed by role |
| `agents`, `conversation_mode` | Architectures and AgentFlow dialogue selection; baseline keeps its continuous conversation |
| `dataset_root`, `graph_root` | Source location and graph packages at `graph_root/<group>/package` |
| `task_ids`, `task_indices`, `num_trials` | Ordered native selection and independent trials; the integration resolves source identities |
| `workers`, `max_retries` | Global concurrency and fresh failure retries |
| `max_steps`, `node_recursion_limit` | Baseline budget and LangGraph step limit per AgentFlow node attempt |
| `output_dir` | Optional artifact directory; otherwise allocate a timestamped directory |

Paths resolve from the working directory. The base class loads and validates graphs for AgentFlow. `node_recursion_limit` passes through AgentFlow to NodeExecutor and controls each node attempt's LangGraph steps, not total task steps or tool calls. Omit it to use the executor default (currently 80). Resolved settings and AgentFlow results record the effective value; baseline results record null for this field. Use `num_trials=1` with retries, or `max_retries=0` for independent trials.

Example run configuration for the hypothetical registration above:

```toml
benchmark = "my_benchmark"
provider = "openrouter"
agents = ["baseline"]
dataset_root = "benchmark/dataset/my_benchmark"
workers = 5
max_retries = 0

[models]
agent = "openai/gpt-5.6-luna"
```

`ModelProvider` resolves unspecified IDs from `config/agents.toml`, or the configured `provider_config` path. The subclass declares required `model_roles`; overrides for other roles fail. Each attempt opens private clients and closes them afterward. Switching providers requires corresponding model IDs and credentials.

Use `--set KEY=TOML` for any common or native setting. Strings need TOML quotes; numeric values and arrays retain their types. Overrides apply in order. Dotted model assignments merge with other configured roles. Setting `task_ids` clears a configured `task_indices`, and vice versa.

```powershell
.\.venv\Scripts\python.exe -m evaluator.cli --config PATH_TO_EXPERIMENT.toml --set workers=1 --set "task_ids=['3','1']"
.\.venv\Scripts\python.exe -m evaluator.cli --config PATH_TO_EXPERIMENT.toml --set "models.agent='MODEL_ID'"
```

## Subclass contract

| Member | Responsibility |
|---|---|
| `config_type` | Settings model extending `EvaluatorConfig`; defaults to the shared model |
| `model_roles` | Required role names; defaults to `("agent",)` |
| `metrics` | Native numeric score-component names for progress; defaults to none |
| `prepare()` | Return a mapping of group names to `EvaluationGroup`; read/validate native data and public policies without model calls or artifact writes |
| `preflight()` | Optional native model probe after output initialization, before scheduling; default does nothing |

`EvaluationGroup` contains ordered `task_ids`, one fresh benchmark construction function per task, the baseline policy prompt, and native provenance. Each function accepts the attempt's model mapping and returns an independent `Benchmark`. Its trials run serially through the existing evaluator loop. Groups use portable directory names, also used for graph selection.

Use [Tau2Evaluator](../../benchmark/integrations/tau2/evaluator.py) or [SOPBenchEvaluator](../../benchmark/integrations/sop_bench/evaluator.py) as examples. The [integration guide](../benchmarks/developing.md#6-register-an-evaluator-subclass) includes a small subclass. No evaluator source changes are needed when adding a registration.

`validate()` resolves settings, selections, and graphs once. `run()` is the public entry point for the whole batch: validation, artifact initialization, preflight, scheduling, and result collection. Its private `_run_job(position)` worker runs one selected task for one architecture, including attempts and retries. Benchmark subclasses inherit this execution lifecycle.

Python callers can instantiate a subclass with a settings dictionary and call `validate()` or `run()` directly. These methods emit no console output. `publish()` saves progress snapshots; the CLI reads those snapshots and prints completed attempts and periodic summaries.

## Outputs and failures

One worker pool covers all architectures and groups. A job is one selected task, including any serial trials. Fresh retries recreate models, case state, conversations, and workspaces after execution/scoring failures. Completed zero scores are retained without retry. All attempts remain available; first-attempt and terminal summaries measure different things.

| Artifact | Contents |
|---|---|
| `run_settings.json` | Resolved configuration, evaluator class, models, selected task IDs, and CLI registry/config paths when used |
| `progress.json` | Jobs, attempts, native outcome identities, metrics, and result paths |
| `first_attempt_summary.json` | First outcomes before fresh retries |
| `summary.json` | Terminal outcomes in requested order |
| `agent/group/job_N/attempt_N/` | Shared case records and attempt-owned workspaces |
| `failure.json` inside an attempt | Construction failure type/settings when no evaluator record exists |
| `preflight_failure.json` | Native preflight failure type |

Without `output_dir`, a new timestamped run directory is created under `benchmark/results/<benchmark>/`. An explicit output directory may exist but must contain no prior run settings, summary, or progress. Existing experiment artifacts are never overwritten. The CLI prints progress at the configured interval and reports newly completed attempts on its next snapshot check, normally within one second. Exit zero includes valid zero rewards; two indicates terminal execution/scoring failures. Construction/persistence failures exit nonzero and preserve earlier artifacts. Native scoring and case cleanup retain the existing `Benchmark`/`PreparedCase` contracts.
