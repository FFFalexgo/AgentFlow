# Subplan 2: Benchmark Results Persistence

Status: planned

Parent plan: [Evaluator Bridge Implementation Subplans](README.md)

Depends on: [Core evaluator and tau2](01_CORE_AND_TAU2.md)

## Goal

Give every benchmark run one reviewable output location on disk. Today `evaluate` returns an in-memory `BenchmarkRun` and writes nothing, while the executor scatters per-case workspaces under `runtime/<policy_id>/exec_<timestamp>/`. This subplan adds a small, benchmark-agnostic results writer that serializes a completed `BenchmarkRun` plus provenance to a single per-run folder, and co-locates each case's execution workspace inside that folder.

The public result is:

```python
from evaluator import AgentFlow, save_run
from benchmark.integrations.tau2 import Tau2Benchmark

run = await benchmark.evaluate(agent)
out_dir = save_run(run, benchmark_name="tau2", provenance=provenance)
# -> benchmark/results/tau2/eval_20260905_143012/
```

This supersedes the "output-file format" line previously marked out of scope in subplan 1 and the design's Section 15: results persistence is now in scope, implemented as a core writer that is separate from and does not change the pure `evaluate` loop.

## Scope

General-purpose core file (benchmark-agnostic, added to `src/evaluator`):

```text
src/evaluator/
  results.py     # eval-run id, output layout, summary, and serialization
```

Test file:

```text
tests/evaluator/
  test_results.py
```

Supporting change:

```text
.gitignore                       # ignore benchmark/results/ output
benchmark/results/.gitkeep       # keep the directory without committing runs
```

No benchmark-specific code is added. `results.py` depends only on the shared contracts (`BenchmarkRun`, `AgentReport`, `BenchmarkResult`) and never imports a benchmark integration or the executor.

## Design decisions

### Output layout

```text
benchmark/results/<benchmark_name>/<eval_run_id>/
  manifest.json      # provenance for the whole run
  summary.json       # aggregate scores and failure counts
  results.json       # the full BenchmarkRun (benchmark_results + agent_reports)
  cases/<run_id>/    # that case's execution workspace (memory, history, resources)
```

- `<benchmark_name>` is supplied by the caller (for example `tau2`, `sop_bench`). It is a plain directory name, validated to contain no path separators.
- `<eval_run_id>` identifies the whole benchmark run.
- `cases/<run_id>/` holds one case execution. `run_id` is the bridge's per-case-execution correlation id (`AgentRequest.run_id`), which is unique within a run because each case is executed exactly once. The executor's own `exec_<timestamp>` directory is created inside this per-case directory, so its second-resolution timestamp can never collide across cases and no timestamp uniqueness is required.

### Eval-run id

`eval_run_id` mirrors the executor's existing convention: `eval_%Y%m%d_%H%M%S` in UTC. The caller may pass an explicit id (for example to align with an external experiment id). If the target directory already exists, the writer fails loudly rather than overwriting a prior run.

### What is written

- `results.json` is `BenchmarkRun.model_dump(mode="json")`. Providers must keep `native_ids`, `score_components`, and `diagnostics` JSON-serializable; the writer does not coerce arbitrary objects.
- `summary.json` is derived from the run: case count, mean score, score by `terminal_reason`, and failure counts by phase (read from each result's `diagnostics["phase"]` when present). It exists so a run can be reviewed without parsing every record.
- `manifest.json` records provenance sufficient to reproduce the run: `eval_run_id`, `created_at` (UTC ISO-8601), `benchmark_name`, a benchmark-config identity string, the agent name, the model id, the policy-graph package identifier, and the case count. Provenance is passed in by the caller; the writer does not introspect the agent or benchmark.
- `cases/<run_id>/` is populated by the agent during the run, not copied afterward. Each `AgentReport.artifacts` already references these paths, so `results.json` stays consistent with the on-disk tree.

### Boundaries

- The pure `evaluate` loop is unchanged and still returns `BenchmarkRun` with no side effects, so it remains offline-testable. Persistence is an explicit, separate call.
- Co-locating case workspaces is arranged by the thin runner that constructs the agent, not by `evaluate` and not by any benchmark integration. For AgentFlow this means pointing its per-case workspace store root at `<eval_run_dir>/cases/`, so the executor writes `cases/<run_id>/<policy_id>/exec_<timestamp>/`. `evaluate` stays agnostic to which agent is under test.
- Baselines that persist nothing still produce `manifest.json`, `summary.json`, and `results.json`; their `cases/` subtree is simply absent or empty.

## Implementation tasks

1. Implement `src/evaluator/results.py`:
   - `new_eval_run_id() -> str` producing `eval_%Y%m%d_%H%M%S` in UTC.
   - `eval_run_dir(benchmark_name, *, results_root=DEFAULT_RESULTS_ROOT, eval_run_id=None) -> Path` that validates `benchmark_name`, defaults `results_root` to `benchmark/results`, allocates the run id, and returns the (not-yet-created) run directory.
   - `summarize(run: BenchmarkRun) -> dict` computing the aggregate described above.
   - `save_run(run, *, benchmark_name, provenance, results_root=DEFAULT_RESULTS_ROOT, eval_run_id=None) -> Path` that creates the run directory, writes `manifest.json`, `summary.json`, and `results.json`, and returns the directory. It fails if the directory already exists.
2. Support co-location: allow the AgentFlow-constructing runner to obtain `<eval_run_dir>/cases` before the run and pass it as the workspace store root, so `AgentFlow.run` nests each case under `run_id`. If `AgentFlow` does not already nest by `run_id`, add that nesting at the AgentFlow boundary only; do not change the shared contracts.
3. Export `save_run` (and `new_eval_run_id`) from `evaluator.__init__`.
4. Add `benchmark/results/` to `.gitignore` and commit `benchmark/results/.gitkeep`.

## Tests

`tests/evaluator/test_results.py` covers, offline with a small hand-built `BenchmarkRun`:

- `save_run` creates `manifest.json`, `summary.json`, and `results.json` under `benchmark/results/<name>/<eval_run_id>/` (using a `tmp_path` results root).
- A fixed `eval_run_id` yields a deterministic directory name and contents.
- `results.json` round-trips back into an equal `BenchmarkRun`.
- `summarize` computes the correct case count, mean score, `terminal_reason` breakdown, and per-phase failure counts on a mixed success/failure run.
- `manifest.json` contains every required provenance field.
- `benchmark_name` values containing a path separator are rejected.
- Writing into an existing run directory fails rather than overwriting.

Tests perform no network calls and do not require a model or a real workspace.

## Exit criteria

This subplan is complete when:

- `save_run(run, benchmark_name=..., provenance=...)` writes one reviewable folder per benchmark run under `benchmark/results/<benchmark_name>/<eval_run_id>/`.
- A real AgentFlow run stores each case's execution workspace under `cases/<run_id>/` inside that same folder.
- `manifest.json`, `summary.json`, and `results.json` are consistent with the returned `BenchmarkRun`.
- The `evaluate` loop and shared contracts are unchanged.
- `results.py` imports no benchmark integration and no executor code.
- `benchmark/results/` is git-ignored and focused offline tests pass.

## Out of scope

- HTML or Markdown report rendering.
- Cross-run aggregation, leaderboards, or comparison views.
- A database, remote upload, or experiment-tracking service.
- Retention, rotation, or cleanup policy for old runs.
- Any change to how the executor names or lays out an individual workspace.
