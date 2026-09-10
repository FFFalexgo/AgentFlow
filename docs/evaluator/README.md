# Evaluator implementation documentation

The evaluator runs a system under test against benchmark-owned cases, keeps execution reports separate from scores, and writes a shared result format. This documentation describes the current implementation in [src/evaluator](../../src/evaluator), including its DeepAgent baseline and the current tau2 integration. Implementation plans remain under `plans/evaluator`.

| Document | Contents |
| --- | --- |
| [Architecture](architecture.md) | Responsibilities, execution lifecycle, conversation loop, failures, and persistence. |
| [Data model](data-model.md) | Request, report, score, tool, and saved-result fields and relationships. |
| [Module reference](module-reference.md) | Every evaluator class/function and the current tau2 integration entry points. |

## Using an agent

The caller supplies `benchmark`, a configured chat `model`, and, for AgentFlow, a policy graph package. AgentFlow defaults to the `"aws"` harness profile. For other providers pass a matching harness key, or explicitly pass `None` to infer the provider from each model.

```python
from evaluator import AgentFlow, BaselineDeepAgent

async with AgentFlow(policy_graph_package, model=model) as agent:
    graph_run = await benchmark.evaluate(agent)

baseline = BaselineDeepAgent(model=baseline_model, system_prompt=policy_text, max_steps=200)
baseline_run = await benchmark.evaluate(baseline)
```

Each integration supplies a stable `task_id` and implements `prepare_case(case)` without execution plumbing. Prepared cases expose `text`, `documents`, and `tools`; the evaluator constructs `AgentRequest` and assigns its `execution_id`. Agents and scoring preserve that ID in their reports and results. Evaluation itself creates no files. Configure AgentFlow's `workspace_store_root` to place its artifacts inside a saved run; see [run persistence](#saving-results).

`AgentFlow.aclose()` closes its supplied models, so use separate model instances or finish all consumers before closing a shared model. The baseline leaves model cleanup to its caller.

## Saving results

`save_run_results(run, output_dir, provenance)` is the single result writer. It retains the former per-case record format and returns a list of summary records. Provenance is a caller-supplied JSON-serializable mapping included in each case record; no separate manifest or whole-run file is written.

```python
from pathlib import Path
from evaluator import save_run_results

run = await benchmark.evaluate(agent)
summary = save_run_results(run, Path("runtime/example"), provenance={"benchmark": "example", "model": model_id})
```

Every benchmark result must include a nonnegative integer `native_ids["index"]` identifying its original source case, including failures. `native_ids["trial"]` defaults to zero. When any trial is nonzero, every record is nested beneath its trial directory. Other native identifiers are preserved unchanged.

```text
<output_dir>/
  summary.json
  task_<index>/
    result.json
```

For repeated trials, the record path is `task_<index>/trial_<trial>/result.json`. Each record combines the source index, trial, execution ID, native identifiers, status, score, score components, terminal reason, output, history, artifact paths, agent/evaluation diagnostics, and provenance. Reserved record fields take precedence over provenance fields. Inline agent history takes precedence over referenced history; otherwise the writer reads the history artifact. AgentFlow output is read from its memory artifact when needed.

`summary.json` is a list of those records with `history`, `output`, and `artifacts` removed and the absolute `result` file path added. It retains individual scores and components without computing means or selecting benchmark-specific aggregation rules. `save_summary(records, output_dir)` writes the same list format and allows runners to combine returned summaries across groups. Existing summaries are replaced.

For AgentFlow, reserve a directory before evaluation to keep its execution artifacts together with the records:

```python
from evaluator import AgentFlow, create_eval_run_dir, save_run_results

output = create_eval_run_dir(policy_id)
async with AgentFlow(policy_graph_package, model=model, workspace_store_root=output / "cases") as agent:
    run = await benchmark.evaluate(agent)
    provenance = {
        "benchmark": benchmark_name,
        "benchmark_config": benchmark_config_id,
        "agent_name": agent.name,
        "model_id": model_id,
        "policy_graph_package": str(policy_graph_package),
    }
summary = save_run_results(run, output, provenance)
```

The caller must supply source indices in results before saving. The tau2 runners retain native indices for failed cases. For multiple agents or domains, pass separate group directories to the writer and use `save_summary` for their combined list.

`create_eval_run_dir(policy_id, *, results_root=DEFAULT_RESULTS_ROOT, eval_run_id=None)` validates directory names, reserves `benchmark/results/<policy_id>/eval_YYYYMMDD_HHMMSS_NNNN/`, and creates an empty `cases/` subtree. The timestamp is UTC; a local integer starts at one and increments when exclusive directory creation encounters a collision. Explicit IDs are used exactly and fail if occupied. This function arranges workspace storage independently of serialization. The default results root is relative to the caller's working directory.

AgentFlow exclusively creates `cases/<escaped_task_id>/<execution_id>/` and passes it as the executor's existing `workspace_store_root`. The executor creates its normal `<policy_id>/<executor_id>/` subtree beneath that attempt directory. Reports preserve the evaluator-assigned attempt ID and reference the executor's files through artifact paths. The executor's API, default layout, timestamp naming, and history remain unchanged. Task IDs are reversibly percent-escaped for portable directory names; duplicate attempt directories are rejected.

Evaluation itself creates no result files. Baselines and preparation failures need no attempt directory. A baseline can be evaluated without reserving a directory and saved afterward. The writer accepts an existing output directory containing workspaces, but rejects an existing case record directory. It never moves or copies workspaces. An empty run writes an empty summary list.

Writes are synchronous and not transactional. A filesystem, serialization, or artifact-read failure can leave partial output; errors propagate to the caller. Artifact references are local paths, so the output is not a self-contained portable bundle.

The former `save_results` name is replaced by `save_run_results`; no alias is retained. The duplicate `save_run`, `summarize`, and `RunProvenance` APIs are removed. Existing saved files are left untouched. See the [data model](data-model.md) for field definitions.

## Verification

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evaluator benchmark/integrations/tau2/test_provider.py benchmark/integrations/tau2/test_dataset.py -q
```

These are offline checks. Current tau2 scores cover communication checks only; native environment, action, and full reward evaluation are not implemented in this integration.

Related documentation: [Executor](../executor/README.md), [AI providers](../ai-provider/README.md), [Project documentation](../README.md).
