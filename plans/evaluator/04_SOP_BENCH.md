# Plan 04: SOP-Bench Acceptance and Evaluation

Revised 2026-09-13. Native referral-abuse v2 integration and one-case live AgentFlow acceptance are complete. A 200-row AgentFlow batch has been launched; its terminal state and results still need verification. Baseline live acceptance and additional SOP datasets remain separate work.

Baseline: [Current status](current_status.md). Index: [Evaluator plans](README.md). Native source and implementation details: [SOP-Bench guide](../../docs/benchmarks/sop_bench/README.md) and [dataset catalog](../../benchmark/dataset/catalog.md).

**Completed integration**

| Component | Implemented scope |
|---|---|
| [provider.py](../../benchmark/integrations/sop_bench/provider.py) | All 200 original referral-abuse v2 CSV rows; ordered row/trial identities; fresh prepared case; six native tools; native parser/comparison; failure diagnostics |
| [evaluator.py](../../benchmark/integrations/sop_bench/evaluator.py) | SOPBenchEvaluatorConfig and SOPBenchEvaluator; ordered groups, fresh task constructors, public SOP for baseline, and native provenance |
| [Registration](../../benchmark/configs/benchmarks.toml) and [development configuration](../../benchmark/configs/sop_bench.toml) | Central `evaluator.cli` selection; one agent role; default development selection is row 0 |
| [Graph package](../../benchmark/graph/sop_bench/referral_abuse_detection_v2/package/) | Migrated six-node referral-abuse graph, native SOP, memory template, and matching overlay |
| [Offline tests](../../benchmark/integrations/sop_bench/tests/) | Real native calls/scoring, isolation, public/private inputs, final-summary extraction, cleanup, identity, persistence, import isolation, and CLI selection |

`SOPBench` inherits `Benchmark.evaluate`; `SOPBenchEvaluator` inherits the existing batch lifecycle. Model scopes, workers, fresh retries, graphs, progress, and saving belong to the shared evaluator. No simulator, judge, Environment, native runner, custom parser hook, or new executor contract is required.

Only `account_id` is supplied as task data. The case owns the labeled dataframe, exposes native evidence through tools, and keeps `final_decision` private. Scoring reuses `OutputParser.parse_decision` and `compare_decisions`, including native fuzzy matching. Native tool bodies and data are retained; documented adaptations cover standalone module loading, parser logging, and restoring the rehabilitation enum `None` after pandas parsing.

Baseline scoring uses explicit report output. AgentFlow scoring reads the last completed node summary from history; the supplied terminal node puts its final XML there. Workspace memory is not a fallback. A completed wrong answer is a valid zero; execution/scoring failures retain incomplete evaluation. Tool accuracy measures call execution success, not whether the policy was followed.

The native source and graph origins, exact existing revisions, and graph compatibility changes are recorded in the linked source documents. Additional SOP-Bench datasets are not covered merely because their downloaded files are present.

**Evidence already available**

- The current offline evaluator and integration check passed 236 tests on 2026-09-13; both registered benchmark dry runs passed. The earlier native tool sweep recorded 1,200 serializable calls across all six tools and 200 rows.
- [First development launch](../../benchmark/results/sop_bench/eval_20260913_011936_0001/summary.json): workspace failure, no native calls, incomplete evaluation.
- [Second development launch](../../benchmark/results/sop_bench/eval_20260913_012017_0001/summary.json): failed agent report after 15 successful native calls, incomplete evaluation. Tool success did not establish agent completion.
- [Accepted development run](../../benchmark/results/sop_bench/eval_20260913_012221_0001/summary.json): source row 0, one worker/trial, no fresh retries, OpenRouter `openai/gpt-5.6-luna`, high reasoning, resolved node limit 80. The report completed with native score 1, parsed decision `account closure`, and five successful paired native calls. Referenced workspace/history artifacts exist.
- [Full-batch settings](../../benchmark/results/sop_bench/eval_20260913_171801_0001/run_settings.json): 200 rows, AgentFlow, five workers, one trial, two fresh retries, and node limit 80. Its [last inspected progress](../../benchmark/results/sop_bench/eval_20260913_171801_0001/progress.json), updated 2026-09-13 17:23:19 UTC, says `running`; no terminal summary was present. Process liveness and completion are unverified.

The three development directories are separate launches, not three independent trials or automatic retries within one run. The accepted case establishes integration behavior, not full-dataset performance. Local evidence paths require retained workspace artifacts. The implementation guide's older “live acceptance pending” statement needs a dated evidence update.

**Next: audit the existing full batch**

1. Establish whether the launched process has ended and inspect saved progress, summaries, failure records, and available exit evidence. Do not infer liveness or successful completion from the progress phase alone.
2. Account for all 200 selected original row IDs and every saved attempt. If interrupted, identify missing evaluations separately and preserve original records. Any recovery uses fresh selections/directories and a clearly labeled aggregation; there is no in-place resume.
3. Verify execution status, `native_evaluation_complete`, parsed output, native score/components, graph/model settings, and accessible artifacts. Check that each recorded native call has exactly one result/error and private labels have not entered visible inputs or saved diagnostics.
4. Report first-attempt and terminal outcomes separately with explicit denominators and missing/incomplete counts. Keep valid zeros. Aggregate native tool accuracy as total successful calls divided by total calls; averaging case ratios answers a different question.
5. Review wrong answers and runtime failures separately. Diagnose graph behavior against the public SOP and observed evidence. Keep development examples separate from any later evaluation used to claim generalization.
6. Record the verified outcome and limitations under `docs/benchmarks/sop_bench/`, linking the retained run evidence. A terminal progress state alone does not complete this step.

The [shared progress-publication issue](TAU2_FOLLOW_UPS.md) was observed during Tau2 baseline execution and has not been repaired. It is a relevant batch reliability dependency, not an established cause of the current SOP-Bench state.

**Then: baseline acceptance and comparison**

Use the existing configuration and shared command for baseline development validation:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/sop_bench.toml --set "agents=['baseline']" --dry-run
```

A future live baseline acceptance run uses that same selection without `--dry-run`. Keep one explicit development case, one worker, one trial, and no fresh retries. Verify the native score and actual call evidence before expanding. A completed wrong answer remains a useful acceptance outcome if execution and scoring are correct.

Before an AgentFlow-versus-baseline batch, fix the selected rows, native SOP/tool/parser versions, agent model/settings, and architecture-specific budgets. Use fresh state per architecture. Declare whether the experiment estimates first-attempt performance or recovery-assisted terminal performance; use `max_retries=0` for independent planned trials. The checked-in development config selects only row 0; a full selection must actually omit the task selector.

**Exit criteria and deferred scope**

| Stage | Exit evidence | State |
|---|---|---|
| Native integration and offline compatibility | Current contracts, real tools/parser, shared CLI selection, and passing focused tests | Complete in current working tree |
| AgentFlow development acceptance | Saved completed execution, native score, final decision, paired native calls, and accessible artifacts | Complete for row 0 |
| AgentFlow full-batch verification | All 200 planned cases accounted for; audited first/terminal results, missingness, call evidence, and provenance | Pending verification of launched run |
| Baseline development acceptance | Equivalent visible SOP/tools, saved native score and execution evidence | Pending |
| Comparative evaluation | Explicit protocol, audited results for both architectures, denominators, budget differences, and limitations | Pending |

Independent repeated trials, graph revisions, and additional SOP datasets require their own defined experiments. Smart Dispute depends on its own native components. This plan revision does not launch or restart a model batch.
