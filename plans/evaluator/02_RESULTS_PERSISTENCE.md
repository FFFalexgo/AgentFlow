Benchmark Results Persistence
=============================

Status: implemented; simplified following review.

Parent plan: [Evaluator Bridge Implementation Subplans](README.md).

The accepted design keeps one per-case result format. Rename the existing writer to `save_run_results(run, output_dir, provenance)` and retain `save_summary(records, output_dir)` for combined summary lists. Remove the duplicate whole-run writer, generic aggregation, and separate provenance model. Provenance stays inside each case record; there is no separate manifest.

Output
------

```text
<output_dir>/
  summary.json
  task_<index>/result.json
  cases/<task_id>/<execution_id>/<policy_id>/<executor_id>/
```

When trials repeat, result records use `task_<index>/trial_<trial>/result.json`. The optional `cases/` subtree holds AgentFlow workspaces created before saving. Each record combines the agent report and benchmark score, preserving output, history, components, diagnostics, native identifiers, artifact paths, and caller provenance. The summary is a list of compact case records with result-file links. Scores are not averaged or otherwise interpreted by the generic writer.

Directory allocation stays separate. `create_eval_run_dir` validates names and reserves a directory under `benchmark/results/<policy_id>/` with a UTC timestamp and collision sequence, or a supplied explicit ID. Runners may also supply their own output directories.

Boundaries
----------

- Evaluation remains independent of result serialization.
- AgentFlow uses only the executor's existing `workspace_store_root` API; executor defaults and history remain unchanged.
- Each benchmark result supplies its source index and optional trial before saving, including failures.
- The writer accepts existing run directories containing workspaces, but rejects existing case record directories.
- Existing summary lists can be replaced through `save_summary`.
- No separate manifest, whole-run serialization, score aggregation framework, database, remote upload, or workspace migration is added.

Verification
------------

Offline tests cover native identity and trial preservation, failed records, provenance, inline and artifact history, collision rejection, directory allocation, and a real scripted AgentFlow run whose saved records reference its workspace. Tau2 runners use `save_run_results` and retain their existing output format.

Usage and limitations are documented in [run persistence](../../docs/evaluator/README.md#saving-results).
