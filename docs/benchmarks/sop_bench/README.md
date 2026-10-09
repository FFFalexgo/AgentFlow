# SOP-Bench integration

The integration supports all 200 `referral_abuse_detection_v2` rows in the downloaded SOP-Bench snapshot. It loads the native six-tool manager and decision parser directly. The existing evaluator owns case execution, tool-call validation/recording, cleanup, retries, model clients, and result persistence. This benchmark needs only an agent model; there is no simulator, judge, environment, or state replay.

## Run

Install the declared runtime dependencies with the project interpreter; native tools require pandas. Run from the repository root:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/sop_bench.toml --dry-run
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/sop_bench.toml
```

The configuration runs source row `0` once through AgentFlow on OpenRouter `openai/gpt-5.6-luna`, with one worker and no retries. It is a development acceptance case. Select other rows with `--set "task_ids=['3','1']"` or `--set "task_indices=[3,1]"`; both refer to original zero-based CSV row numbers and preserve requested order. `account_id` remains a separate native identifier. Independent repetitions use `--set num_trials=N --set max_retries=0`.

To run all rows, omit task selection entirely, including the example configuration that selects row `0`:

```powershell
.\.venv\Scripts\python.exe -m evaluator.cli --benchmark sop_bench --set "provider='openrouter'" --set "models.agent='openai/gpt-5.6-luna'" --set workers=5 --set max_retries=2
```

Use `--set "agents=['baseline']"` for a continuous baseline agent supplied with the same native SOP and tools. Use `--set "provider='aws'" --set "models.agent='AWS_MODEL_ID'"` to change providers, with the existing AWS configuration. SOP-Bench constructs only the agent role, even if model defaults also define simulator/judge roles. `graph_root` selects a root containing `referral_abuse_detection_v2/package/`; it applies to AgentFlow. `dataset_root` selects another download with the same layout and native contract; its source/data revisions are recorded as unknown rather than claiming the bundled revision.

The shared command saves a new timestamped run directory, prints each attempt's outcome, and reports progress every 120 seconds. `--status PATH_TO_RUN` reads saved progress. See [batch configuration and artifacts](../../evaluator/instructions.md). No SOP-specific batch driver or monitoring script is needed.

[SOPBenchEvaluator](../../../benchmark/integrations/sop_bench/evaluator.py) extends the shared `Evaluator` with native row selection and the public SOP. Models, graph loading, limits, workers, and saved attempts belong to the base class. Register its class in `benchmark/configs/benchmarks.toml`; no native CLI hook is needed.

## Python API and ownership

```python
from evaluator import AgentFlow, ModelProvider, save_run_results
from benchmark.integrations.sop_bench import SOPBench

benchmark = SOPBench(task_ids=("0",))
provider = ModelProvider(roles=("agent",))
with provider.open() as models:
    agent = AgentFlow(
        "benchmark/graph/sop_bench/referral_abuse_detection_v2/package",
        model=models["agent"],
        profile_key=provider.profile_key,
    )
    run = await benchmark.evaluate(agent)
save_run_results(run, output_dir, provider.provenance)
```

The async caller supplies `output_dir`. For a baseline, supply `benchmark.sop` as its system prompt. The shared CLI adds source, data, selection, graph, limit, and model provenance automatically.

`SOPBench.cases()` yields a source row and trial. Public request text and `task.json` contain only `account_id`; expected `final_decision` stays private. `PreparedCase.open()` constructs a fresh native manager, binds methods named by `toolspecs.json`, and exposes them through `ToolSession`. Each case has its own dataframe and transcript. No manual list of tool names or separate dispatch loop is maintained.

The native tools return account facts and generic enforcement guidance; they do not return the gold decision. Their CSV contains labels internally, but neither the dataframe nor that file is supplied to the agent. Model and workspace tools belong to the executor and are distinct from the six native benchmark tools.

**Graph memory handoff**

Package version 1.2.0 uses structured execution memory with 29 predefined variables, each with a definition and execution scope. Nodes return domain fields in `structured_result` and leave their outer `memory` field null. Policy calculations, thresholds, domain output schemas, and the six-node order are unchanged.

Every node configures the package-local [PersistReferralResults hook](../../../benchmark/graph/sop_bench/referral_abuse_detection_v2/package/hooks/memory.py) through `overlay.json`. After the executor validates and records the node result, this deterministic hook validates its domain fields against the package's JSON Schema and returns `HookResult(memory=MemoryUpdate(predefined_values=values))`. It makes no model calls. The executor applies the delta under the memory-store lock before advancing. Evidence stays in node history; earlier variables, working variables, notes, and metadata remain intact.

Assigning the same values makes hook replay idempotent, including an interruption after the memory write but before hook completion. Required nullable fields omitted by the executor's `exclude_none` serialization are restored to null according to the output schema. This preserves null violation dates and non-applicable severity; the rehabilitation enum `"None"` remains a string. Invalid domain values or memory-write failures stop execution before the next node.

Downstream nodes use canonical variables in the injected `<agent_memory>` context, refreshed at each attempt. Memory is not a directly readable or writable agent filesystem path. The terminal node returns XML in `structured_result.final_decision_xml` and keeps its summary narrative.

Each node's `result_requirement` separately describes its `structured_result` fields and brief narrative `summary`, followed by any evidence requirements. Shared memory and persistence instructions live in the overlay's `graph_guidance`.

SOP-Bench dry runs parse the selected graph's memory template and validate its execution-ID placeholder and graph identity before opening clients or creating artifacts. Run settings record `graph_versions` and `scoring_inputs` alongside the existing provider, model, reasoning, and execution limits.

## Native scoring and recorded calls

The source `OutputParser.parse_decision` parses the final text and `compare_decisions` compares it with the private CSV label. This preserves native format fallbacks and fuzzy comparison, including case, underscore/hyphen normalization, and substring matching. It is not a stricter exact-string metric. No second implementation of the policy's enforcement rules is used to grade the agent.

For a graph report with declared history, scoring calls `AgentReport.read_structure_output()` and reads the last completed node's `structured_result.final_decision_xml`. A custom graph must expose that nonempty string too. Baselines use their explicit `report.output`. Summary and workspace memory are never scoring fallbacks. Missing decisions, malformed payloads, and unreadable declared history fail scoring through the existing failure path; completed incorrect decisions remain valid zeros. The reader does not populate `report.output` or establish customer delivery.

| Result field | Meaning |
|---|---|
| `score` | One if execution completed and the native decision comparison passed; otherwise zero |
| `native_evaluation_complete` | Whether native decision scoring completed; failures retain an explicit false flag |
| `decision_correct` | Native parser/comparator outcome, independent of execution status |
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
- The graph and overlay originate from `origin/bm/sop-bench-referral-abuse` at `0c270254b2966797a74dfef6080a9533112106c2`. The policy matches the downloaded SOP. Package version 1.2.0 migrates the memory template, persistence hook, prompt guidance, and scoring input to structured contracts. The first node still uses `on_missing_input="block"`, and the existing overlay binding matches the revised graph.

The native parser contains support for other output formats; retaining that file avoids rewriting its scoring behavior. Other SOP-Bench datasets, agent/runtime packages, registry, generic loader, evaluator orchestration, metrics aggregation, and upstream CLI are not runtime dependencies of this integration.

## Verification

The updated tests execute the actual six-node package with a scripted model and native tools for development rows 0 and 1. They check every memory handoff, null values, narrative summaries with structured scoring, case isolation, saved evidence, recoverable tool errors, model failures, and hook resume before or after a memory write. Scoring tests cover baseline text, structured decisions, wrong answers, incomplete execution, and missing decision fields. Dry-run tests reject invalid memory metadata without opening clients or writing artifacts. Run:

```powershell
.\.venv\Scripts\python.exe -m pytest benchmark/integrations/sop_bench/tests tests/evaluator -q --show-capture=no
```

All six tools were also executed for every source row offline: 1,200 calls completed with valid JSON and no execution errors. This verifies tool/data compatibility, not agent performance.

Live development validation on 2026-10-08 (America/Toronto) ran version 1.2.0 on original rows 0 through 19 using the Codex provider, `gpt-5.6-luna`, high reasoning, five workers, one trial, no fresh retries, and 50 steps per node attempt. Run `eval_20261009_001018_0001` completed in 167.09 seconds with 20/20 correct decisions, no execution failures, and no node retries. This is a development subset result, not a full-dataset accuracy estimate. The run directory uses UTC in its identifier.

The saved [verification](../../../benchmark/results/sop_bench/eval_20261009_001018_0001/verification.json) confirms 120 completed node attempts, 120 successful deterministic hooks, and 100/100 successful native tool calls. Each final memory contains the expected 29 variables and matches both the validated node outputs and applied hook deltas. Nodes supplied no memory updates themselves, terminal summaries remained narrative, and scoring read structured XML. The run made 156 model calls, reporting 3,189,153 input tokens, 52,314 output tokens, and 477,696 cached input tokens. Median case duration was 35.39 seconds.

Two existing recording/configuration issues remain visible: the evaluator registers the Codex harness profile as `codex`, while the model reports `codex-app-server`, so this run used the default profile. No excluded harness tools were invoked. Node `agent_record.reasoning_effort` remains `unspecified`; the run settings and model-response metadata both confirm `high`. These issues were observed without changing the running experiment.

The same version 1.2.0 development subset was evaluated on OpenRouter `google/gemma-4-31b-it` on 2026-10-08 (America/Toronto), with high reasoning requested, five workers, one trial, no fresh-case retries, and 50 steps per node attempt. Run `eval_20261009_010832_0001` completed in 780.08 seconds: task success rate, execution completion rate, and conditional task success rate were all 20/20 (100%); native tool accuracy was 100/100 (100%). Decisions use the native parser/comparator; these aggregate rates follow SOP-Bench definitions without invoking the upstream `MetricsCalculator`. All 20 parsed decisions also match the expected labels after case normalization, without requiring fuzzy substring matching.

The Gemma [verification](../../../benchmark/results/sop_bench/eval_20261009_010832_0001/verification.json) records 120 completed nodes, 120 successful hooks, and no memory/result/hook mismatches. Cases 4 and 14 each needed one node retry because `apply_enforcement_action` printed JSON instead of calling the result tool; both recovered. The run made 144 model calls, with 1,153,824 input tokens, 103,686 output tokens, 445,120 cached input tokens, and $0.16243224 in provider-reported cost. Median case duration was 185.96 seconds. Node model latency is unpopulated for this provider, so the report uses recorded wall time. This matches Luna's decision success on these 20 development cases; it does not establish full-benchmark equivalence.

The current executor default is 50 steps per node attempt; explicitly set `node_recursion_limit=80` when comparing with the historical run below, which used that limit. Keep first-attempt outcomes and terminal outcomes with retries separate.

Historical live validation on 2026-09-13 used package version 1.1.0 with AgentFlow on OpenRouter `openai/gpt-5.6-luna`, high reasoning, five workers, one trial, and 80 steps per node. The full experiment produced 200 scored terminal outcomes: 194 correct and six incorrect, for 97.00% accuracy. This is not a performance measurement of version 1.2.0; scripted tests establish compatibility, not model accuracy. Verification confirmed 1,200 successful post-node hooks, 1,000 memory handoffs, and no terminal missing-input failures. Native tool accuracy was 1,025/1,025 for terminal attempts and 1,030/1,030 across all saved attempts. Five unnecessary downstream native calls and four recovered node-output validation retries were recorded.

The primary run, `eval_20260913_183737_0001`, exited after a Windows error replacing `progress.json`, leaving five rows without saved outcomes. Only those rows were recovered in `eval_20260913_185846_0001`; another row recovered from an execution error through the primary run's retry mechanism. No row exceeded two fresh retries, and completed incorrect decisions were not retried. First attempts produced 188 correct decisions across 195 saved records (96.41% saved-score mean), with five missing records; first-attempt success across all 200 selected rows was 94.00%. Original results remain preserved, and the primary output directory contains `combined_terminal_summary.json` and `verification.json` covering both runs under `benchmark/results/sop_bench/`.
