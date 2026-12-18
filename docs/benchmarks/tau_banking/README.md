Banking knowledge
==========================

The [tau_banking registration](../../../benchmark/configs/tau_banking.toml) uses [BankingEvaluator](../../../benchmark/integrations/tau_banking/evaluator.py) with AgentFlow's evaluator CLI. The native text runner checks 97 tasks and 698 public documents. The existing tau2 retail and telecom integration is separate.

Use a clean tau checkout at the revision pinned by the evaluator in `benchmark/.upstream/tau`. In that checkout, use `uv sync --frozen --no-editable --python 3.12 --extra knowledge`. The worker sets TAU2_DATA_DIR from the checkout and omits temperature and provider seed.

Offline controls
----------------

From the AgentFlow root, create the single-node test workflows in a fresh directory. The replay uses scripted models and the real native runner. The tests create their own temporary workflows.

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m benchmark.integrations.tau_banking.controllers --output benchmark/graph/tau_banking
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau_banking.toml --dry-run
.\.venv\Scripts\python.exe -m benchmark.integrations.tau_banking.tests.replay
$env:NATIVE_TAU_ROOT = (Resolve-Path benchmark/.upstream/tau).Path
.\.venv\Scripts\python.exe -m pytest -q benchmark/integrations/tau_banking/tests
```

Banking uses the native `KB_search` tool with BM25 over the public knowledge base. The scripted examples exercise a customer card application, an omitted transfer and a language assertion. The expected native scores for tasks 001, 004 and 102 are 1, 0 and 1.

Set `--dataset-root`, `--graph-root` or `--output` on the replay command to override its paths. Replays require the test workflow and allowlisted tasks. Use the [standard evaluator](../scheduled-runs.md) to select a compiled workflow and inspect RQ3 results.
