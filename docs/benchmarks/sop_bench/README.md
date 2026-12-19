# SOP-Bench integration

The integration supports all 200 `referral_abuse_detection_v2` rows in the downloaded SOP-Bench snapshot. It loads the native six-tool manager and decision parser directly. The existing evaluator owns case execution, tool-call validation/recording, cleanup, retries, model clients, and result persistence. This benchmark needs only an agent model; there is no simulator, judge, environment, or state replay.

## Run

Install the declared runtime dependencies with the project interpreter; native tools require pandas. Run from the repository root:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/sop_bench.toml --dry-run
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/sop_bench.toml
```

The configuration runs source row `0` once through AgentFlow on Bedrock `global.openai.gpt-5.6-luna`, with ten workers and one retry. It is a development acceptance case. Select other rows with `--set "task_ids=['3','1']"` or `--set "task_indices=[3,1]"`; both refer to original zero-based CSV row numbers and preserve requested order. `account_id` remains a separate native identifier.

To run all rows, omit task selection entirely, including the example configuration that selects row `0`:

```powershell
.\.venv\Scripts\python.exe -m evaluator.cli --benchmark sop_bench --set "models.agent='global.openai.gpt-5.6-luna'" --set workers=5 --set max_retries=2
```

Use `--set "agents=['baseline']"` for a continuous baseline agent supplied with the same native SOP and tools. `models.agent` is a model ID in `config/agents.toml` (for example `global.openai.gpt-5.6-luna`, or `{ model, alias }`); that table sets the provider and inference settings, so there is no `provider` option. Use `--set "models.agent='MODEL_ID'"` to change the agent model, and add an alias in `config/agents.toml` to adjust its settings. SOP-Bench declares only the `agent` model role, so only that role is selected, and a `hook` model is selected only when `models.hook` is set. `graph_root` selects a root containing `referral_abuse_detection_v2/package/`; it applies to AgentFlow. `dataset_root` selects another download with the same layout and native contract; its source/data revisions are recorded as unknown rather than claiming the bundled revision.

The shared command saves a new timestamped run directory, prints each attempt's outcome, and reports progress every 120 seconds. `--status PATH_TO_RUN` reads saved progress. See [batch configuration and artifacts](../../evaluator/instructions.md). No SOP-specific batch driver or monitoring script is needed.

[SOPBenchEvaluator](../../../benchmark/integrations/sop_bench/evaluator.py) extends the shared `Evaluator` with native row selection and the public SOP. Models, graph loading, limits, workers, and saved attempts belong to the base class. Register its class in `benchmark/configs/benchmarks.toml`; no native CLI hook is needed.

## Python API and ownership

```python
from evaluator import AgentFlow, save_run_results
from provider import ModelProvider
from benchmark.integrations.sop_bench import SOPBench

benchmark = SOPBench(task_ids=("0",))
provider = ModelProvider()
with provider.open() as session:
    agent = AgentFlow(
        "benchmark/graph/sop_bench/referral_abuse_detection_v2/package",
        provider_session=session,
    )
    run = await benchmark.evaluate(agent)
provenance = {"model": provider.describe(provider.default("agent")).model_dump(mode="json")}
save_run_results(run, output_dir, provenance)
```

The async caller supplies `output_dir`. For a baseline, supply `benchmark.sop` as its system prompt. The shared CLI adds source, data, selection, graph, limit, and model provenance automatically.

`SOPBench.cases()` yields one source row per selected task. Public request text and `task.json` contain only `account_id`; expected `final_decision` stays private. `PreparedCase.open()` constructs a fresh native manager, binds methods named by `toolspecs.json`, and exposes them through `ToolSession`. Each case has its own dataframe and transcript. No manual list of tool names or separate dispatch loop is maintained.

The native tools return account facts and generic enforcement guidance; they do not return the gold decision. Their CSV contains labels internally, but neither the dataframe nor that file is supplied to the agent. Model and workspace tools belong to the executor and are distinct from the six native benchmark tools.

**Graph memory handoff**

Package version 1.2.0 returns domain fields directly in each node's `structured_result`; `state_updates` is no longer part of its prompts or schemas. The outer `NodeResult` retains summary, evidence references, and reason codes. Policy calculations, thresholds, and the six-node order are unchanged.

Every node configures the package-local [PersistReferralResults hook](../../../benchmark/graph/sop_bench/referral_abuse_detection_v2/package/hooks/memory.py) through `overlay.json`. After the executor validates and records the node result, this deterministic hook validates the domain fields against the package's JSON Schema and returns a memory update through the existing `HookResult.memory` contract. It makes no model calls. The executor persists the updated memory before advancing, using JSON by default, and supplies it in the next node's `<agent_memory>` block. Executor and evaluator code are unchanged.

The hook rebuilds its marked memory section from completed node results, including evidence references, while preserving text before the marker. Rebuilding makes replay idempotent and preserves earlier node sections without trusting model edits to generated memory. Optional fields the agent omitted are left out. "No value" is the explicit string `not_applicable` (`last_violation_date` when there is no prior violation, `risk_severity` for No Violation or INCONCLUSIVE), not JSON null; see [Representing "no value"](../../executor/dev-guide-output-schema.md#representing-no-value-not_applicable). The hook skips only omitted optional fields; the rehabilitation enum `"None"` remains a string. Invalid domain values or memory-write failures stop execution before the next node.

Nodes return outputs instead of editing memory themselves. Downstream nodes use the relevant source-node entries in the `notes` field of the `<agent_memory>` block; no tool call is needed to access them. Package version 1.2.0 places terminal XML only in `structured_result.final_decision_xml`; the outer `summary` stays a narrative explanation. The terminal prompt and overlay describe this scoring contract explicitly.

## Native scoring and recorded calls

The source `OutputParser.parse_decision` parses the selected decision text and `compare_decisions` compares it with the private CSV label. Native fuzzy comparison, including case, underscore/hyphen normalization, and substring matching, is unchanged. Baseline text retains the native format fallbacks; AgentFlow must supply a valid XML field as described below. No second implementation of the policy's enforcement rules is used to grade the agent.

For AgentFlow reports with declared history, scoring reads the latest attempt of `emit_final_decision_xml`, requires it to be completed, and extracts `result.structured_result.final_decision_xml`. The value must contain a single `final_decision` tag with a nonempty plain-text decision and no surrounding content. Missing or malformed history, an absent or unsuccessful terminal attempt, or an invalid XML field fails scoring. Summary, workspace memory, explicit report output, and earlier successful terminal attempts are not fallbacks. Custom graphs must use the same terminal node and field contract.

Baseline reports without a history artifact are scored from `report.output`. Incomplete executions receive zero without parsing a decision and retain their execution status. Valid but incorrect decisions remain completed zero scores; malformed AgentFlow results follow the evaluator's scoring-failure path. Shared report readers and other benchmark scorers are unchanged. Saved experiment snapshots and previously recorded scores are not rewritten.

| Result field | Meaning |
|---|---|
| `score` | One if execution completed and the native decision comparison passed; otherwise zero |
| `native_evaluation_complete` | Whether native decision scoring completed; failures retain an explicit false flag |
| `decision_correct` | Native parser/comparator outcome when decision scoring completes |
| `execution_completed` | Whether the agent report completed |
| `tool_call_count`, `successful_tool_calls` | Recorded native domain calls and calls returning without tool errors |
| `tool_accuracy` | Successful native calls divided by native calls, or null for no calls |
| `diagnostics.evaluation.trajectory` in saved records | Ordered native calls, arguments, results, and errors |
| `diagnostics.evaluation.predicted_output` | Parsed agent decision, without the expected label |

Native tool accuracy measures execution success, not whether the agent chose the right tools or gathered all required evidence. Across a batch, compute it as total successful calls divided by total calls; an unweighted average of case ratios is a different statistic. CLI progress reports the mean decision score. Executor file/tool activity remains available in the agent's saved history.

A completed wrong answer is a valid zero and is not automatically retried. Opening, agent, or scoring errors retain identity, available calls, and incomplete evaluation through the existing shared failure path. Partial/noncompleted executions cannot receive a positive decision score. Expected native account-lookup errors are recorded as recoverable tool errors; unexpected implementation failures remain failures.

## Source and adaptations

Source: [amazon-science/SOP-Bench](https://github.com/amazon-science/SOP-Bench/tree/2fdce4c57e6b02b725d5437ec079c142cffd8e07), revision `2fdce4c57e6b02b725d5437ec079c142cffd8e07`, licensed [CC-BY-NC-4.0](../../../benchmark/dataset/sop-bench/LICENSE). The retained license, source, and data files were compared directly against this revision on 2026-09-12, allowing line-ending differences and the documented parser logging adaptation. See the [dataset catalog](../../../benchmark/dataset/catalog.md).

The snapshot under `benchmark/dataset/sop-bench/` was downloaded as a source archive without a nested Git repository. Its revision matches the one recorded by [the remote referral-abuse implementation](https://github.com/FFFalexgo/AgentFlow/blob/bm/sop-bench-abuse-cc/docs/referral-abuse-hard-baseline.md).

These files under `src/amazon_sop_bench/benchmarks/data/referral_abuse_detection_v2/` are selected for version control and remain unchanged from upstream:

| File | Purpose |
|---|---|
| `sop.txt` | Native referral-abuse v2 procedure |
| `metadata.json` | Declares `account_id` as the input and `final_decision` as the scored output |
| `test_set_with_outputs.csv` | All 200 original cases, evidence fields, and expected decisions |
| `toolspecs.json` | Names, descriptions, and argument schemas for the six native tools |
| `tools.py` | Native CSV-backed evidence lookups and informational tool |

The upstream license and `src/amazon_sop_bench/evaluation/parser.py` are also retained. The unused `test_set_without_outputs.csv`, other benchmarks, and the remaining upstream runtime/evaluator source stay available locally but ignored. The native tools read the labeled CSV internally and expose selected evidence fields without returning the expected decision.

- Reuse `ReferralAbuseDetectionV2Manager` from native `tools.py` and discover its exposed functions using native `toolspecs.json`. Their names, argument descriptions, and business function bodies remain unchanged.
- Retain native `evaluation/parser.py` at its source location. Replace only its package-specific logger import with standard-library logging. Load the two standalone modules by file path so the upstream package initializer cannot import its agents, providers, or runner.
- Read metadata and CSV with the standard library rather than importing the upstream loader's runner/type dependencies. Source IDs are original row indices, independent of filtering or retries.
- pandas reads the policy enum `account_rehabilitation_status="None"` as NaN. The integration restores that one field to the literal string `"None"` before JSON serialization; genuine missing violation dates stay JSON null. The source CSV is unchanged.
- The graph and overlay originate from `origin/bm/sop-bench-referral-abuse` at `0c270254b2966797a74dfef6080a9533112106c2`. The policy matches the downloaded SOP. Policy calculations, thresholds, and six-node order are retained. Package version 1.2.0 adapts prompts and domain output schemas to the current memory-based executor using the package-local hook described above. For compatibility with the current loader, the first node uses `on_missing_input="block"`, the package includes the required execution-ID memory template, and the existing overlay binding matches the revised graph.

The native parser contains support for other output formats; retaining that file avoids rewriting its scoring behavior. Other SOP-Bench datasets, agent/runtime packages, registry, generic loader, evaluator orchestration, metrics aggregation, and upstream CLI are not runtime dependencies of this integration.

## Verification

Focused tests cover source selection, real tools, case isolation, public/private inputs, native positive and negative scores, terminal structured XML extraction independent of summary, malformed or missing terminal results, failure cleanup/identity, persisted call evidence, and CLI role selection. Run:

```powershell
.\.venv\Scripts\python.exe -m pytest benchmark/integrations/sop_bench/tests benchmark/integrations/tau2/tests tests/evaluator -q --show-capture=no
```

All six tools were also executed for every source row offline: 1,200 calls completed with valid JSON and no execution errors. This verifies tool/data compatibility, not agent performance.

Live validation on 2026-09-13 used package version 1.1.0 with AgentFlow on `openai/gpt-5.6-luna` (before the provider refactor), high reasoning, five workers, one trial, and 80 steps per node. The full experiment produced 200 scored terminal outcomes: 194 correct and six incorrect, for 97.00% accuracy. Verification confirmed 1,200 successful post-node hooks, 1,000 memory handoffs, and no terminal missing-input failures. Native tool accuracy was 1,025/1,025 for terminal attempts and 1,030/1,030 across all saved attempts. Five unnecessary downstream native calls and four recovered node-output validation retries were recorded.

The primary run, `eval_20260913_183737_0001`, exited after a Windows error replacing `progress.json`, leaving five rows without saved outcomes. Only those rows were recovered in `eval_20260913_185846_0001`; another row recovered from an execution error through the primary run's retry mechanism. No row exceeded two fresh retries, and completed incorrect decisions were not retried. First attempts produced 188 correct decisions across 195 saved records (96.41% saved-score mean), with five missing records; first-attempt success across all 200 selected rows was 94.00%. Original results remain preserved, and the primary output directory contains `combined_terminal_summary.json` and `verification.json` covering both runs under `benchmark/results/sop_bench/`.
