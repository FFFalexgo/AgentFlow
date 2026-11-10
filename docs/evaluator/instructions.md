# Evaluator instructions

Use `evaluator.cli` to validate configuration, run registered benchmarks, and inspect progress. The shared [Evaluator](../../src/evaluator/evaluator.py) owns model setup, graph loading, workers, retries, and result saving. Benchmark subclasses prepare native datasets and scoring; they do not modify the CLI parser.

## Run a configured benchmark

Install the evaluator CLI's optional Rich dependency with `python -m pip install ".[evaluator]"` or `poetry install -E evaluator`. Core AgentFlow installation does not require Rich.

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

The CLI prints the output directory and uses Rich Live to maintain an in-memory runtime-event panel, one overall evaluator bar, and one aggregate status row. Progress is the number of terminal agent/task jobs divided by all selected jobs; active attempts do not invent percentages from model tokens, graph nodes, or elapsed time. Each panel event uses the same `time severity [agent/group/task (attempt N)] source: message` format; setup events use `[preflight]`. The panel retains the eight most recent distinct warnings for the duration of the run and increments a repeat count when the same warning recurs for the same task and source. Events are not written to a log file. Redirected output prints normal warnings and one completion row per task instead of terminal control sequences. Inspect the run from another terminal with `python -m evaluator.cli --status PATH_TO_RUN`. Status reads saved progress without loading a registry, benchmark, or model. See the [benchmark developer guide](../benchmarks/developing.md#7-run-agentflow-versus-baseline) for task-selection examples and architecture comparisons.

Use `--progress-interval SECONDS` to change the redirected-output summary interval from its default of 120 seconds. The interactive Rich display refreshes independently. This option belongs to the CLI and is not an `EvaluatorConfig` field, a run TOML setting, or a `--set` override. It does not change when the evaluator saves progress.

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
| `provider_config`, `models`, `model_overrides` | Agent model file (default `config/agents.toml`), per-role model IDs, and optional per-role overrides of that model's settings for this run; base settings live in that file |
| `agents`, `conversation_mode` | Architectures and AgentFlow dialogue selection; baseline keeps its continuous conversation |
| `dataset_root`, `graph_root` | Source location and graph packages at `graph_root/<group>/package` |
| `task_ids`, `task_indices`, `num_trials` | Ordered native selection and independent trials; the integration resolves source identities |
| `workers`, `max_retries` | Global concurrency and fresh failure retries |
| `max_steps`, `node_recursion_limit` | Baseline budget and LangGraph step limit per AgentFlow node attempt |
| `output_dir` | Optional artifact directory; otherwise allocate a timestamped directory |

`models.agent` and `models.hook` replace the provider's `executor` and `hook` profile defaults once during configuration. AgentFlow, baseline, and LLM-routing receive the resulting session, not extra selection arguments. A node's workspace `model_profile` still selects that profile's own default; an executor override is not applied to another profile. A hook chooses its own profile with `invoke_agent(..., model_profile="hook")` (the default); the run config chooses which model that profile uses. Without `models.hook`, the `hook` profile defaults to the executor's model, so `[agents.hook.models]` must offer every executor model.

`model_overrides.<role>` is the benchmark-level layer on top of `config/agents.toml` (base `[models]`, then the profile entry). Each table replaces parameters of the model that role selects, and `unset = [...]` removes inherited ones, for this run only:

```toml
[models]
hook = "global.anthropic.claude-haiku-4-5-20251001-v1:0"

[model_overrides.hook]
unset = ["thinking", "any_tool_choice_with_thinking"]
max_tokens = 32000
```

The role must be selected (`hook` only when `models.hook` is set), each parameter must be accepted by the provider, and each `unset` key must be set below it. Two roles that select the same model must give the same override. From the CLI: `--set model_overrides.hook.max_tokens=32000`.

Paths resolve from the working directory. The base class loads and validates graphs for AgentFlow. `node_recursion_limit` passes through AgentFlow to NodeExecutor and controls each node attempt's LangGraph steps, not total task steps or tool calls. Omit it to use the executor default (currently 80). Resolved settings and AgentFlow results record the effective value; baseline results record null for this field. Use `num_trials=1` with retries, or `max_retries=0` for independent trials.

Example run configuration for the hypothetical registration above:

```toml
benchmark = "my_benchmark"
agents = ["baseline"]
dataset_root = "benchmark/dataset/my_benchmark"
workers = 5
max_retries = 0

[models]
agent = "openai/gpt-5.6-luna"  # model ID in [agents.executor.models]
```

`Evaluator` uses `provider.ModelProvider` directly to resolve unspecified IDs from `config/agents.toml`, or the configured `provider_config` path. Role mapping stays in `Evaluator`; the subclass declares required `model_roles`, and overrides for other roles fail. Each attempt opens a private provider session and closes it after scoring. Switching providers requires corresponding model IDs and credentials.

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

`EvaluationGroup` contains ordered `task_ids`, one fresh benchmark construction function per task, the baseline policy prompt, and native provenance. Each function (normally `partial(MyBenchmark, native_args...)`) is called with keyword-only `provider_session` and `model_selections`, which every `Benchmark` accepts through its base constructor, and returns an independent `Benchmark`. Benchmarks resolve the role models they need in distinct scopes and never change a model inside a tool loop. Its trials run serially through the existing evaluator loop. Groups use portable directory names, also used for graph selection. The session stays open through scoring, finalization, and cleanup.

Use [Tau2Evaluator](../../benchmark/integrations/tau2/evaluator.py) or [SOPBenchEvaluator](../../benchmark/integrations/sop_bench/evaluator.py) as examples. The [integration guide](../benchmarks/developing.md#6-register-an-evaluator-subclass) includes a small subclass. No evaluator source changes are needed when adding a registration.

`validate()` resolves settings, selections, and graphs once. `run()` is the public entry point for the whole batch: validation, artifact initialization, preflight, scheduling, and result collection. Its private `_run_job(position)` worker runs one selected task for one architecture, including attempts and retries. Benchmark subclasses inherit this execution lifecycle.

Python callers can instantiate a subclass with a settings dictionary and call `validate()` or `run()` directly. Apart from provider warnings, these methods emit no console output. Identical unsupported-`reasoning_effort` warnings are reported once per run and model instead of once per task-owned model scope. `publish()` saves progress snapshots; the CLI reads those snapshots and renders the overall evaluator bar or redirected completion rows.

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

Without `output_dir`, a new timestamped run directory is created under `benchmark/results/<benchmark>/`. An explicit output directory may exist but must contain no prior run settings, summary, or progress. Existing experiment artifacts are never overwritten. In a terminal, the CLI updates the Rich event panel, overall bar, and status row in place; redirected output reports each completed task once and prints summaries at the configured interval. Exit zero includes valid zero rewards; two indicates terminal execution/scoring failures. Construction/persistence failures exit nonzero and preserve earlier artifacts. Native scoring and case cleanup retain the existing `Benchmark`/`PreparedCase` contracts.
