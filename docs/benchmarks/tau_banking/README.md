Banking knowledge
==========================

The [tau_banking registration](../../../benchmark/configs/tau_banking.toml) uses [BankingEvaluator](../../../benchmark/integrations/tau_banking/evaluator.py) with AgentFlow's evaluator CLI. The native text runner checks 97 tasks and 698 public documents. The existing tau2 retail and telecom integration is separate.

Use a clean tau checkout at the revision pinned by the evaluator in `../Policy2Graph/benchmark/.upstream/tau`. In that checkout, use `uv sync --frozen --no-editable --python 3.12 --extra knowledge`. The worker sets TAU2_DATA_DIR from the checkout and omits temperature and provider seed.

From the AgentFlow root, create the public controllers once in a fresh directory. The example assumes sibling checkouts.

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m benchmark.integrations.tau_banking.controllers --output ../Policy2Graph/output/benchmark/graphs/tau_banking
```

Run `.\run.ps1 -m benchmark.run export-episodes --config benchmark/configs/tau.toml` from Policy2Graph. Back in AgentFlow, validate the [frozen schedule](../scheduled-runs.md) and replay the offline fixtures.

```powershell
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau_banking.toml --dry-run
.\.venv\Scripts\python.exe -m benchmark.integrations.tau_banking.tests.replay
$env:EPISODE_REPLAYS = (Resolve-Path ../Policy2Graph).Path
.\.venv\Scripts\python.exe -m pytest -q benchmark/integrations/tau_banking/tests
```

The actor has only the native KB_search path. The fixture returns a fixed prefix of the knowledge base within the evidence budget. Measured runs require a query-dependent retriever. Task 001 exercises a user-side card application, task 004 omits a required transfer and should fail, and task 102 exercises a referral assertion.

The default replay writes `benchmark/results/tau_banking/replay-03/results.jsonl`. Pass `--output <fresh-directory>` to the replay command for subsequent checks. Only scripted controls use recorded model responses.
