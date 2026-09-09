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

`AgentFlow.aclose()` closes its supplied models, so use separate model instances or finish all consumers before closing a shared model. The baseline leaves model cleanup to its caller.

## Saving results

```python
from pathlib import Path
from evaluator import save_results

summary = save_results(baseline_run, Path("runtime/comparison/baseline"), provenance={"benchmark": "example", "model": model_name})
```

Every benchmark result must carry its source index in `native_ids["index"]` before saving, including failures. The shared evaluator cannot recover a benchmark's native index on its own. The tau2 runner supplies these identifiers after execution. See the [data model](data-model.md) for repetition and identity rules.

## Verification

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evaluator benchmark/integrations/tau2/test_provider.py benchmark/integrations/tau2/test_dataset.py -q
```

These are offline checks. Current tau2 scores cover communication checks only; native environment, action, and full reward evaluation are not implemented in this integration.

Related documentation: [Executor](../executor/README.md), [AI providers](../ai-provider/README.md), [Project documentation](../README.md).
