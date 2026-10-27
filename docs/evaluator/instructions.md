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

Progress snapshots attempt atomic replacement up to five times, 50 ms apart, because Windows readers can briefly lock `progress.json`. Persistent write failures still propagate.

## Configuration files

| File | Purpose |
|---|---|
| [benchmark/configs/benchmarks.toml](../../benchmark/configs/benchmarks.toml) | Maps benchmark names to importable Evaluator subclasses |
| [benchmark/configs/sop_bench.toml](../../benchmark/configs/sop_bench.toml), [tau2.toml](../../benchmark/configs/tau2.toml) | Selects a benchmark, tasks, models, directories, and execution limits for a run |
| [config/agents.toml](../../config/agents.toml) | Supplies provider/model defaults when the run configuration omits them |

Choose a run configuration with `--config PATH`. Its `benchmark` field selects the registered class; `--benchmark NAME` overrides that selection. Use `--registry PATH`, or `registry = "PATH"` in the run TOML, for a different registry. `provider_config` is a file path, never a table. When the run TOML contains an `openrouter` table, the CLI passes that same file path to `ModelProvider` and keeps the provider table out of `EvaluatorConfig`. A separate provider file remains supported when the run file has no `openrouter` table. Relative paths resolve from the working directory.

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
| `agents`, `conversation_mode` | Select `baseline`, `agentflow`, `agentflow_full_policy`, or `agentflow_llm_routing`; AgentFlow dialogue selection; baseline and LLM routing keep continuous conversations |
| `dataset_root`, `graph_root` | Source location and graph packages at `graph_root/<group>/package` |
| `task_ids`, `task_indices`, `num_trials` | Ordered native selection and independent trials; the integration resolves source identities |
| `workers`, `max_retries` | Global concurrency and fresh failure retries |
| `max_steps`, `node_recursion_limit` | Baseline budget and LangGraph step limit per AgentFlow node attempt or LLM-routing step |
| `output_dir` | Optional artifact directory; otherwise allocate a timestamped directory |

Paths resolve from the working directory. The base class loads and validates graphs for AgentFlow. `node_recursion_limit` passes through AgentFlow to NodeExecutor and controls each node attempt's LangGraph steps, not total task steps or tool calls. Omit it to use the executor default (currently 80). Resolved settings and AgentFlow results record the effective value; baseline results record null for this field. Use `num_trials=1` with retries, or `max_retries=0` for independent trials.

For the localization ablation, select `agents = ["baseline", "agentflow", "agentflow_full_policy"]`, or select `agentflow_full_policy` alone. Each source package must contain a nonempty UTF-8 `policy.md` with the complete policy corpus. The evaluator appends that text to every original node prompt and exposes the union of the package's overlay tool references at every node. Benchmark-supplied tools already reach every node. Guidance, topology, result schemas, hooks, memory, and execution budgets are preserved. This measures the combined effect of policy and tool scoping while retaining local guidance.

`--dry-run` validates the derived graph and overlay without writing files or opening models. An actual run generates one package per group at `<output_dir>/agentflow_full_policy/<group>/package/`, including supporting files, before model preflight. All tasks and trials in that group reuse the generated package through the existing AgentFlow executor. The source package is never edited, and each new run uses its current policy and prompts. Existing result fields `agent` and `graph_package` identify the arm and its saved package. Use `num_trials = 3` and `max_retries = 0` for three independent trials; node-level attempt budgets remain those of the original graph.

For model-controlled graph execution, select `agentflow_llm_routing`. The evaluator reads the original package without transforming it and creates one persistent DeepAgent per case/trial. Its system prompt contains every node ID, title, category, and original successor/branch guidance. Each step supplies only the current node's policy prompt and result requirement, plus new public conversation. All agent-side case tools and the union of overlay tools are available throughout; case-owned tools take precedence on name collisions. Customer-only tools stay with the simulator. Framework filesystem and delegation tools are unavailable.

The evaluator-local response contains `status` (`waiting`, `advance`, `completed`, or `blocked`), `summary`, optional `assistant_message`, and optional `next_node_id`. Waiting delivers one customer exchange and repeats the current node; advancing accepts any existing node ID, including self, backward, or non-successor transitions. Structured-response validation errors are returned to the model for correction within the existing `node_recursion_limit`, matching AgentFlow's structured-output handling. Unknown destination IDs still fail without route correction. Execution begins at the first entry node and allows at most twice the graph's node count in iterations, including waiting. Each iteration uses `node_recursion_limit`; native customer limits and termination still apply. Exhausting either execution budget produces `max_steps`.

This arm uses conversation/tool history instead of executor memory, hooks, output schemas, or per-node retries. It reads local policy prompts and routing guidance, not executor-specific overlay guidance. It currently supports text-based cases such as Telecom and Smart Dispute. Report it as model-controlled graph execution: persistent history and global tool availability change alongside routing ownership. Scoring and persistence are unchanged; the existing report diagnostics retain the selected steps, end node, and iteration limit, and history retains model/tool messages. Results identify the original `graph_package` and record `conversation_mode="full"` regardless of the AgentFlow setting.

Select ablations through CLI overrides on the existing benchmark configurations; do not create separate ablation TOML files. These examples select the full-policy and LLM-routing arms, three independent trials, and Haiku 4.5 through OpenRouter. Telecom uses all 40 pinned test cases; Smart Dispute uses all 50 current cases. Sonnet 5 stays fixed as simulator and, where needed, judge. Dataset counts describe the current checkout; freeze the desired sources before paper runs.

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau2.toml --set 'domains=["telecom"]' --set 'split="test"' --set 'agents=["agentflow_full_policy","agentflow_llm_routing"]' --set 'provider="openrouter"' --set 'models.agent="anthropic/claude-haiku-4.5"' --set 'models.simulator="anthropic/claude-sonnet-5"' --set 'models.judge="anthropic/claude-sonnet-5"' --set 'num_trials=3' --set 'max_retries=0' --set 'workers=4' --dry-run
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/smart_dispute.toml --set 'agents=["agentflow_full_policy","agentflow_llm_routing"]' --set 'provider="openrouter"' --set 'models.agent="anthropic/claude-haiku-4.5"' --set 'models.simulator="anthropic/claude-sonnet-5"' --set 'num_trials=3' --set 'max_retries=0' --set 'workers=4' --dry-run
```

Remove `--dry-run` to execute the selected experiment. Replace the agent override with `--set 'models.agent="openai/gpt-5.6-luna"'` for Luna. Each dataset/model combination gets a separate run directory. The two selected ablations produce 240 Telecom episodes or 300 Smart Dispute episodes per model. To select all four arms, replace the arms override with `--set 'agents=["baseline","agentflow","agentflow_full_policy","agentflow_llm_routing"]'`; that produces 480 Telecom or 600 Smart Dispute episodes per model.

For a single-case Telecom routing smoke test, append `--set 'agents=["agentflow_llm_routing"]' --set 'task_indices=[17]' --set 'num_trials=1' --set 'workers=1'` to the Telecom command. Later overrides replace earlier ones; source index 17 belongs to the pinned test split.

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

`ModelProvider` reads `config/agents.toml` by default, or the file named by `provider_config`. A combined benchmark/provider file supplies role models under `[models]`; it does not also read the default provider file. Gemma 4 26B A4B defaults to Google Vertex with fallbacks disabled even when the file has no routing entry. To pin it explicitly, use `[openrouter."google/gemma-4-26b-a4b-it".provider]` with `only = ["google-vertex/global"]` and `allow_fallbacks = false`. An explicit provider table overrides this default; an empty table opts into OpenRouter default routing. Routing follows the selected model ID regardless of its role. Other models use default routing, and services other than OpenRouter ignore the `openrouter` section. Edit routing in the file rather than with `--set`; a combined file cannot also point `provider_config` at a different file. The subclass declares required `model_roles`; overrides for other roles fail. Each attempt opens private clients and closes them afterward. Switching providers requires corresponding model IDs and credentials.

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
