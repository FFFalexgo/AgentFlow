CRM-Agent-Bench
==========================

The [crm registration](../../../benchmark/configs/crm.toml) uses [CrmEvaluator](../../../benchmark/integrations/crm/evaluator.py) with AgentFlow's evaluator CLI. The native worker checks the original lock, 555 tasks and nine domains. Windows paths are normalized before comparing the lock. Each task can retrieve only its own domain policy.

Use a clean Salesforce CRM-Agent-Bench checkout at the revision pinned by the evaluator in `benchmark/.upstream/crm`. In that checkout, use `uv sync --frozen --no-editable --python 3.12`. With PYTHONPATH set to src, the upstream gold check is `uv run --frozen python -m harness.benchmark_spec --gold`. Preserve the original lock.

Offline controls
----------------

From the AgentFlow root, create the single-node test workflows in a fresh directory. The replay uses scripted models and the real native runner. The tests create their own temporary workflows.

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m benchmark.integrations.crm.controllers --output benchmark/graph/crm
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/crm.toml --dry-run
.\.venv\Scripts\python.exe -m benchmark.integrations.crm.tests.replay
$env:NATIVE_CRM_ROOT = (Resolve-Path benchmark/.upstream/crm).Path
.\.venv\Scripts\python.exe -m pytest -q benchmark/integrations/crm/tests
```

The `search_policy` tool returns the active domain policy and stays outside the business action log. The harness evaluates action order, arguments, state, forbidden actions and semantic assertions where applicable. The scripted retail example exercises a refused return and expects a pass.

Set `--dataset-root`, `--graph-root` or `--output` on the replay command to override its paths. Replays require the test workflow and allowlisted tasks. Use the [standard evaluator](../scheduled-runs.md) to select a compiled workflow and inspect RQ3 results.
