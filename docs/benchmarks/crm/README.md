CRM-Agent-Bench
==========================

The [crm registration](../../../benchmark/configs/crm.toml) uses [CrmEvaluator](../../../benchmark/integrations/crm/evaluator.py) with AgentFlow's evaluator CLI. The native worker checks the original lock, 555 tasks and nine domains. Windows paths are normalized before comparing the lock. Each task can retrieve only its own domain policy.

Use a clean Salesforce CRM-Agent-Bench checkout at the revision pinned by the evaluator in `../Policy2Graph/benchmark/.upstream/crm`. In that checkout, use `uv sync --frozen --no-editable --python 3.12`. With PYTHONPATH set to src, the upstream gold check is `uv run --frozen python -m harness.benchmark_spec --gold`. Preserve the original lock.

From the AgentFlow root, create the public controllers once in a fresh directory. The example assumes sibling checkouts.

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m benchmark.integrations.crm.controllers --output ../Policy2Graph/output/benchmark/graphs/crm
```

Run `.\run.ps1 -m benchmark.run export-episodes --config benchmark/configs/crm.toml` from Policy2Graph. Back in AgentFlow, validate the [frozen schedule](../scheduled-runs.md) and replay the offline fixtures.

```powershell
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/crm.toml --dry-run
.\.venv\Scripts\python.exe -m benchmark.integrations.crm.tests.replay
$env:EPISODE_REPLAYS = (Resolve-Path ../Policy2Graph).Path
.\.venv\Scripts\python.exe -m pytest -q benchmark/integrations/crm/tests
```

The search_policy tool stays outside the native business action log. The native runner evaluates order, arguments, state, forbidden actions and semantic assertions using semantic-communication-v6 where required. The fixture exercises a refused return with two business actions and a scripted judge.

The default replay writes `benchmark/results/crm/replay-03/results.jsonl`. Pass `--output <fresh-directory>` to the replay command for subsequent checks. Only scripted controls use recorded model responses.
