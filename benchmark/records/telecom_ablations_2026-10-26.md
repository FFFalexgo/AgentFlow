# Telecom ablation experiment record

Recorded on 2026-10-26. This record retains the two complete Telecom ablation evaluations from this session. Earlier interrupted provider-debugging batches, single-case smoke tests, and offline unit tests are excluded. Failed agent trajectories remain in the denominator when the native evaluator produced a valid score.

The broader [retained experiment table](experiments_2026-10-26.md) also includes the earlier benchmark suites.

| Benchmark and selection | Arm | Provider and model | Cases × trials | Workers | Native successes | Native success rate | Execution statuses |
|---|---|---|---|---|---|---|---|
| τ²-bench Telecom, all 40 pinned test cases | `agentflow_full_policy` | Codex, `gpt-5.6-luna` | 40 × 1 | 5 | 39 / 40 | 97.50% | 35 completed; 4 needs_review; 1 blocked |
| τ²-bench Telecom, all 40 pinned test cases | `agentflow_llm_routing` | Codex, `gpt-5.6-luna` | 40 × 1 | 5 | 18 / 40 | 45.00% | 34 completed; 6 max_steps |

Both arms use `gpt-5.6-luna` for agent, simulator, and judge, with reasoning effort `high`, one independent trial, `max_retries=0`, `node_recursion_limit=80`, and full conversation mode. Native customer limits are 40 customer exchanges and 20 user-tool turns. The saved simulator seed is null. The source package is `benchmark/graph/tau2/telecom/package`.

The full-policy arm appends the package's complete `policy.md` to every original node prompt and makes the union of package tools available at every node. It retains the normal AgentFlow executor, topology, guidance, schemas, memory, hooks, and node-attempt budgets. The generated package is saved in the main run directory.

The LLM-routing arm uses the original graph as guidance for a persistent agent with global agent-side tools. The model can select any existing node, including self and backward transitions. Its 13-node graph permits 26 routing-loop iterations, with the separate 80-step limit on each iteration. It uses conversation history rather than the executor's memory, hooks, node output schemas, overlay guidance, or per-node retries. This is a model-controlled graph execution ablation; it does not isolate routing ownership alone.

Native success means a saved native score of 1. All 80 records have `native_evaluation_complete=true`; execution status is reported separately. The six routing `max_steps` cases are recorded `GraphRecursionError` outcomes and are included. These are single-trial testing results, with no matched baseline or ordinary AgentFlow run in this batch; they do not establish repeated-run reliability or a localization effect by themselves.

| Saved evidence | Role |
|---|---|
| [Main run settings](../results/tau2/eval_20261026_174440_0001/run_settings.json) | Shared configuration and the selected 40 native task IDs |
| [Combined summary](../results/tau2/eval_20261026_174440_0001/combined_summary.json) | Authoritative 80-row record, with a path to each saved case result |
| [Main run summary](../results/tau2/eval_20261026_174440_0001/summary.json) | 40 full-policy results and 39 routing results |
| [Recovered routing case](../results/tau2/eval_20261026_185209_0001/summary.json) | The remaining routing case, source index 1619, scored 0 |
| [Recovery settings](../results/tau2/eval_20261026_185209_0001/run_settings.json) | Matching execution settings with only routing and source index 1619 selected |

The main batch saved 79 results. A Windows file-replacement error while publishing `progress.json` prevented routing job 33, source index 1619, from reaching model execution. After adding the bounded progress-write retry, that unexecuted case was run once through the CLI with the same model and budgets. The combined summary retains the original 79 results and adds this one result; it does not replace a scored failure. The original main-run progress file still reflects the interruption.

Record verification checked all 80 saved result files against the combined summary, unique `(arm, native task ID, trial)` identities, exact coverage of the pinned test split in both arms, matching model/provider/budget settings, and the complete native-scoring flags. Raw run artifacts remain under the Git-ignored `benchmark/results/` directory; the links above resolve in the originating workspace and require those artifacts on another machine.
