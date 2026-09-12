# Batch experiments

Run from the repository root using the project interpreter. The CLI reads a flat TOML configuration; command-line flags override matching settings. Paths resolve from the working directory. Credentials stay in the existing provider configuration and `.env`.

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m benchmark.experiments --config benchmark/configs/tau2_test.toml --dry-run
.\.venv\Scripts\python.exe -m benchmark.experiments --config benchmark/configs/tau2_test.toml
```

The checked-in configuration selects all 40 retail and 40 telecom test tasks, five workers total, Luna for agent/judge, Sonnet 5 for simulator, 40 customer calls, and at most two fresh retries after execution or scoring failures. It prints a completion line per attempt and progress every 120 seconds. A new timestamped output directory is allocated automatically. `--output-dir PATH` instead requires a new directory. `--dry-run` validates selection, graphs, and settings without creating clients, writing artifacts, or probing models.

Select cases without writing a script:

```powershell
.\.venv\Scripts\python.exe -m benchmark.experiments --config benchmark/configs/tau2_test.toml --domains telecom --task-indices 267 --max-retries 0
.\.venv\Scripts\python.exe -m benchmark.experiments --config benchmark/configs/tau2_test.toml --domains retail --task-ids 39 49 60 --simulator-model openai/gpt-5.6-luna
```

Task IDs and source indices require one domain and must belong to the selected split. `--num-trials N --max-retries 0` runs independent trials. Retry-enabled CLI runs require one trial. Fresh retries recreate the case, models, conversation, and workspace; they do not restore state. Completed, fully scored zeros are retained without automatic retry. A diagnostic rerun of a zero starts a separate experiment.

Use `--provider aws` with all three AWS model IDs, or supply another TOML file, to switch providers. Model IDs are provider-specific: overriding the provider alone does not translate OpenRouter IDs. AWS uses the existing AWS settings. `--model-config PATH` changes the underlying agent/model defaults.

AgentFlow currently uses the executor's existing 80-step node limit. `expected_node_limit = 80` checks that value before execution and records it in result provenance; it does not change it. `--max-steps` applies only to the baseline. This batch interface adds no executor configuration API or monkeypatch.

Read progress from another terminal:

```powershell
.\.venv\Scripts\python.exe -m benchmark.experiments --status PATH_TO_RUN
```

Progress shows completed jobs, active job positions/attempts, execution failures, and mean scores over finished outcomes, with each metric's denominator. In the CLI, one job is one selected task; the general Python API can use multiple serial cases per job with retries disabled. Numeric metric values are reported as stored; the runner does not recompute rewards.

| Artifact | Contents |
|---|---|
| `run_settings.json` | Resolved CLI configuration, models, and exact task IDs |
| `progress.json` | Atomic progress snapshots, all jobs and attempts, outcome identities and result paths |
| `first_attempt_summary.json` | First-attempt outcomes for comparison without retries |
| `summary.json` | Terminal outcome of each job, retaining caller order |
| `agent/group/job_N/attempt_N/` | Shared evaluator result records and attempt-owned workspaces |
| `failure.json` inside an attempt | Exception type and settings when construction fails before an evaluator record exists |
| `preflight_failure.json` | Exception type if judge preflight fails before task scheduling |

Exit status is zero when all executions and evaluations completed, including valid zero rewards; two indicates terminal execution/scoring failures. Setup, runner, or persistence exceptions exit nonzero and preserve earlier artifacts. No checkpoint/resume facility is added. First-attempt and terminal summaries measure different things; retries are not independent trials or Pass³ estimates.

The Python `benchmark.experiments.run()` API remains general purpose. Scheduling, fresh retries, progress, model lifetime, and persistence live there. Tau2-specific CLI selection and judge preflight live in `benchmark/integrations/tau2/experiments.py`; only CLI dispatch imports that integration. Future benchmark CLI selections should supply their native factories and provenance to the same runner.
