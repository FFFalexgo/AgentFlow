Native execution in AgentFlow
=============================

[Banking](tau_banking/README.md) and [CRM](crm/README.md) run independently. Each registration reads its own native checkout at `dataset_root` and uses that checkout's virtual environment unless `python` is set. Each workflow lives at `<graph_root>/<domain>/package/`. Relative paths start at the AgentFlow working directory.

Workflow input
--------------

A workflow may come from any local directory. For a sibling Policy2Graph checkout, compile the retail workflow into `../Policy2Graph/output/graphs/crm/retail`. The standard loader reads the graph, its memory template and referenced policy from the resulting `package` directory. The ontology, knowledge graph and construction evidence stay with the compiler. No Policy2Graph process or installed module is required.

Run from the AgentFlow root with the corresponding native checkout prepared. Each dry run validates the dataset revision, native inventory, task selection and workflow package without model calls.

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/crm.toml --set "graph_root='../Policy2Graph/output/graphs/crm'" --dry-run
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau_banking.toml --set "graph_root='../Policy2Graph/output/graphs/tau_banking'" --dry-run
```

Use `retail` for the sample CRM task and `banking_knowledge` for Banking. Each run accepts one domain. Select cases with `task_ids` or zero-based `task_indices` and run CRM domains separately. Banking can omit both selectors to run the full suite. Set `num_trials` to a positive integer to repeat each task in a fresh native environment. The default is one trial. The workflow must use the benchmark's public tools, send replies through `ask_customer` and conclude when the customer session ends. A dry run checks loading only.

Execution and reports
---------------------

For live evaluation, use a separate configuration with `live = true` and a fresh output directory. Install the AgentFlow Codex dependency group and authenticate locally. The actor uses the configured executor model. Native simulator and judge calls use LiteLLM with `OPENAI_API_KEY` and can incur charges. Set `simulator` and `judge` separately as needed. The offline replays use scripted models and measure integration behavior only.

AgentFlow writes standard settings, progress and results under `benchmark/results/<benchmark>/` unless `output_dir` is set. Keep the directory private. It includes grading criteria in `trials.json`, native traces in `restricted/` and the execution report in `rq3.json`. Task success requires a native pass and every required check. Banking also requires normal termination. The report gives successes W, graded trials G and scheduled trials N. Task Success Rate is `100 × W / N`. Missing results and provider or judge outages stay in N and outside G. The report separates unknown compliance checks from confirmed violations. Live reports aggregate observed token, latency and cost records by role. Missing measurements stay null. Three trials also yield the fraction of completely graded tasks that passed all three or at least one trial.

Run `python -m benchmark.integrations.native_report <run-directory>` with the project interpreter to regenerate the report offline. Add `--compare <other-run-directory>` to compare matching settings. The difference is left minus right in percentage points. Intervals use 2,000 paired draws of whole tasks within each domain with seed 0. Incomplete comparisons retain the missing identities and omit the interval. Results stay in AgentFlow.
