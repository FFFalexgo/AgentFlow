# Tau2 test run: manuscript comparison and telecom failure diagnosis

This analysis examines `benchmark/results/tau2_test/eval_20260912_154012_0001`: 40 telecom and 40 retail test tasks, AgentFlow, OpenRouter `openai/gpt-5.6-luna` for agent/simulator/judge, high reasoning, full conversation, and five concurrent workers. It uses saved results, native trajectories, node histories, and read-only queries of the existing checkpoint databases. The initial diagnosis made no production changes or additional model calls. The follow-up at the end records the subsequently requested simulator and limit changes; the original results, graphs, and manuscript remain unchanged.

## Comparison with the manuscript

Both manuscript versions report the same relevant GPT-5.6 Luna results. The [NeurIPS manuscript](../../manuscript_NeurIPS/neurips_2026.tex) defines Pass¹ as the mean task-success rate across three runs and Pass³ as the fraction of tasks succeeding in all three trials. Its appendix reports Stage Pass¹ of 92.50% for telecom and 68.33% for retail; the main table reports Pass³ of 87.5% and 60.0%, respectively. See source lines 110, 127, 201, 223, and 229. The [ACL manuscript](../../manuscript/acl_latex.tex) agrees.

| Domain | Paper Stage Pass¹, mean of three runs | This run, first attempt | This run, terminal attempt after permitted retries | First-attempt difference from paper |
|---|---:|---:|---:|---:|
| Telecom | 92.50% | 28/40 = 70.0% | 29/40 = 72.5% | -22.50 percentage points |
| Retail | 68.33% | 30/40 = 75.0% | 32/40 = 80.0% | +6.67 percentage points |

The denominator here is every selected task. A task counts as passing only when it has a complete native evaluation with full reward. The earlier telecom figure of 29/35 = 82.86% is the average among complete evaluations; it excludes five incomplete tasks. It is not the all-task success rate and should not be compared directly with the paper's Pass¹.

The retry rule was status other than completed, incomplete native evaluation, or runner exception, with at most two fresh retries. Completed, fully scored zero rewards were not retried. These conditional retries do not provide three independent trials for every task, so neither Pass³ nor a paper-style three-run Pass¹ can be calculated from this batch. First-attempt results are the closest single-run comparison.

There is also a confirmed graph mismatch. The manuscript describes a five-node retail graph with one decision; the graph saved in this run has one node, `handle_retail_requests`. Both the saved and current telecom graphs have 13 nodes, but matching counts alone do not establish identical prompts, topology, runtime settings, or source versions. The saved graph JSON for each domain matches its current package. The manuscript text does not establish the exact task IDs, simulator/judge configuration, or runtime limits needed to reproduce these numbers. This batch therefore does not establish either a reproduction of the paper or a measured improvement over its retail condition. No baseline was run in this batch.

The terminal component results are:

| Domain | Complete native evaluations | Environment reward, evaluated components | Action reward, evaluated components | Combined reward, complete evaluations |
|---|---:|---:|---:|---:|
| Telecom | 35/40 | 29/33 = 87.88% | 30/33 = 90.91% | 29/35 = 82.86% |
| Retail | 40/40 | 33/40 = 82.50% | 26/40 = 65.00% | 32/40 = 80.00% |

Two blocked telecom cases received valid early-termination zero rewards without individual environment/action evaluation. Five failed cases have incomplete evaluation. The manuscript reports task success, not these separate component averages.

## Dominant failure mechanism

All seven unsuccessful telecom executions followed the same pattern across all three whole-case attempts. Every one of these 21 executions reached the 20-call customer budget, and its first interrupted troubleshooting node hit the graph recursion limit after exactly 16 tool calls.

1. [NodeExecutor](../../../src/executor/node_executor.py) fixes `NODE_RECURSION_LIMIT = 50` and passes it to `agent.invoke` (lines 17 and 136-143). This is a LangGraph step limit, including model and middleware steps. It is not a budget of 50 domain tool calls. The saved checkpoint metadata records step 50 after 16 tool calls in each of the 21 first interrupted troubleshooting attempts.
2. The telecom graph puts the complete mobile-data or MMS procedure inside one process node: `troubleshoot_mobile_data` or `troubleshoot_mms`. Each can require many sequential account operations, customer diagnostics, corrections, confirmations, and retests. These are long repair workflows despite the graph having 13 nodes overall.
3. Those nodes use `on_error="retry"` and `max_attempts=3`. The coordinator starts a fresh model attempt after the recursion error. The same benchmark case, mutated databases, and customer-call counter remain live.
4. [Tau2Config and the provider](../../../benchmark/integrations/tau2/provider.py) set `max_ask_customer=20` by default (line 32). The next call after that budget returns “The customer is no longer available to answer questions.” Further domain calls are rejected with “The customer interaction has ended.” (lines 183-201). The opening greeting is additional: the recorded dialogue contains the opening response plus 20 customer responses in each of the 21 executions.
5. The model then either attempts another domain call and fails, or returns a missing-input result and becomes blocked. A fresh whole-case retry restarts the databases and model conversations, but encounters the same two limits again.

Across these 21 executions, node histories contain 23 recursion-limit errors, 28 interaction-ended errors, eight missing-input results, and one invalid structured output. The structured-output error occurred during task 1953's third identification attempt and was recovered before troubleshooting. It does not explain the common failure pattern. The recorded terminal errors for these seven tasks are runtime/interaction limits, not OpenRouter authentication or rate-limit errors.

The experiment runner's `max_steps=200` applies only to `BaselineDeepAgent`; it is not passed to AgentFlow. AgentFlow results correctly record that setting as null. Changing this experiment argument would not increase the 50-step node limit. `max_user_tool_turns=20` is a separate bound inside each customer response; the shared 20-call customer budget is the relevant exhausted interaction limit here.

## A retry also loses evidence of successful writes

This is an additional correctness problem, not just wasted time. [AgentFlow](../../../src/evaluator/agentflow.py) creates a new node attempt using `request.messages(conversation_mode)` (lines 158-168). The tau2 [conversation callback](../../../benchmark/integrations/tau2/provider.py) returns delivered assistant/customer text and excludes messages with tool calls (lines 151-159). Previous agent tool calls/results are therefore absent from that supplied dialogue. The executor assigns a different checkpoint thread to each node attempt; its retry instruction supplies the previous error, not the previous tool transcript.

The checkpoint records and native tool results show two concrete repeated writes in the terminal attempts:

| Task | First troubleshooting attempt | Next node attempt | Observed effect |
|---|---|---|---|
| 248 | Call 16 successfully executes `refuel_data(..., gb_amount=2)`, then reaches step 50 | Performs account lookups and executes the same refuel again | `new_data_refueling_gb` rises from 2.0 to 4.0, with two simulated $4 charges |
| 2279 | Call 16 successfully executes `refuel_data(..., gb_amount=2)`, then reaches step 50 | Performs account lookups and executes the same refuel again | `new_data_refueling_gb` rises from 2.0 to 4.0, with two simulated $4 charges |

The previous customer confirmation survives in the dialogue, but the successful write result does not. The observed repeat crosses an internal node-retry boundary, not a fresh whole-case retry. Preserving mutable state while restarting the model without its action evidence makes these retries unsafe for non-idempotent benchmark operations.

## What happened in each terminal attempt

All task links below point to the saved third whole-case attempt.

| Source index | Status | Last delivered customer step and remaining work |
|---|---|---|
| [248](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/tasks/telecom/248/attempt_3/agentflow/telecom/task_248/result.json) | Failed; scoring incomplete | Customer call 20 disconnects the poor VPN after enabling roaming/data, refueling, disabling Data Saver, and switching to 4G/5G. The final speed test is refused because the budget is exhausted. A node retry also duplicated the refuel. |
| [251](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/tasks/telecom/251/attempt_3/agentflow/telecom/task_251/result.json) | Failed; scoring incomplete | Customer call 20 disconnects the VPN after several earlier repairs, including Airplane Mode. The final speed test is refused. |
| [1619](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/tasks/telecom/1619/attempt_3/agentflow/telecom/task_1619/result.json) | Failed; scoring incomplete | Customer call 20 asks for messaging-app permissions. The simulator asks which app name to use; the budget prevents clarification and the missing-permission repairs. |
| [1953](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/tasks/telecom/1953/attempt_3/agentflow/telecom/task_1953/result.json) | Failed; scoring incomplete | Customer call 20 reboots the phone and applies the scheduled APN reset after permission repairs. The next MMS verification is refused. The earlier identification structured-output failure recovered. |
| [1983](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/tasks/telecom/1983/attempt_3/agentflow/telecom/task_1983/result.json) | Failed; scoring incomplete | Customer call 20 discovers Wi-Fi Calling is on. Turning it off and completing the permission repairs remain outstanding. This execution has two recursion-limit interruptions before the final interaction-ended error. |
| [2089](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/tasks/telecom/2089/attempt_3/agentflow/telecom/task_2089/result.json) | Blocked; valid native zero | Customer call 20 asks for messaging-app permissions, and the simulator asks for the app name. Permission and APN work remain. Calls 5-13 were consumed by SIM/power-off/restart negotiation before reseating finally succeeded. |
| [2279](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/tasks/telecom/2279/attempt_3/agentflow/telecom/task_2279/result.json) | Blocked; valid native zero | Customer call 20 retests MMS after disabling Wi-Fi Calling; MMS still fails. Permission and APN work remain. A node retry also duplicated the refuel. |

For 248, 251, and 1953, the last repair may have corrected the remaining device fault, but the saved result does not contain a completed state evaluation. It would be incorrect to award a pass from the conversational description alone.

There are avoidable interaction costs beyond the two limits. The customer sometimes rejects requests containing multiple actions, forcing another call. Task 2089 repeatedly negotiates a power-off procedure when the simulator offers Restart. Tasks 1619 and 2089 require an app name at the permission step; task 1953 spends two extra exchanges establishing that name. Task 248 asks for `check_status_and_network`, which the customer does not execute as named and instead asks which check to do. Repeated account lookups after node restarts also consume the graph budget. The model and graph wording contribute to inefficiency; a budget increase alone does not guarantee all seven tasks will pass.

## Why five scores are missing but two are zero

The shared [evaluation loop](../../../src/evaluator/evaluate.py) skips `prepared.evaluate` when an agent report has status `failed` (lines 143-151). Those five records contain an error placeholder score of zero with `native_evaluation_complete=false`. Blocked reports do reach the native scorer, which returns zero for premature termination. Thus the seven cases are not seven complete native reward failures.

There are also four completed telecom tasks with genuine zero native reward: 183, 263, 267, and 2280. Together with these seven execution failures/blocks, they account for the 11 tasks without full reward out of 40.

## Diagnostic visibility

On the recursion exceptions, the node-history entries have `trajectory=null` and no corresponding raw trajectory JSON. The runtime reads messages from the exception, but these exceptions do not supply them. The native benchmark transcript and existing SQLite checkpoints still contain useful evidence. Read-only inspection of checkpoint message writes established the exact 16-call cutoffs and repeated refuels. Consequently, executor-call totals derived only from emitted node histories omit calls inside these failed attempts; successful native call/result pairing alone does not establish complete executor-history coverage.

## Recommended next work

For reproducing the manuscript, first recover its frozen graph packages and runtime/model/simulator settings. The current one-node retail graph is a different condition. Do not label a conditional-retry result as Pass³.

For the runtime defects, first make node retries preserve evidence of successful agent calls, or prevent retrying a state-mutating node without that evidence. Stop attempting domain work once the case's interaction budget is exhausted. Then address both execution budgets together: raising `max_ask_customer` is already a benchmark configuration change, but it does not alter AgentFlow's per-node recursion limit. Keeping the executor unchanged requires making the benchmark graph's repair nodes small enough for the existing limit; changing that limit would require a separately reviewed executor change. Do not use a global monkeypatch.

Clarify the telecom node instructions so each customer request maps to a supported device action and supplies or obtains necessary arguments without unnecessary negotiation. Any subsequent run of these inspected tasks should be described as diagnostic verification. Establish a fresh, consistently configured evaluation before making new manuscript performance claims.

Evidence is preserved in the run's [settings](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/run_settings.json), [attempt ledger](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/progress.json), [terminal summary](../../../benchmark/results/tau2_test/eval_20260912_154012_0001/summary.json), and each result's referenced workspace checkpoint database.

## Follow-up: repetition audit before changing the limits

The question was whether the first limit failures were predominantly caused by recurring calls without progress. We inspected all 21 first interrupted troubleshooting attempts, comparing tool names, arguments, returned results, and intervening repairs. Counting the name `ask_customer` alone would misclassify the whole conversation as repetition: this tool carries different diagnoses, repair instructions, confirmations, and retests.

Across the 336 calls preceding those first interruptions, 233 were `ask_customer`, 45 were `get_details_by_id`, 20 were customer lookups, 18 were `get_data_usage`, 11 were `refuel_data`, and nine were `enable_roaming`. The account-detail queries often use the same function for different line or plan IDs.

- Eighteen of the 21 first interrupted attempts contained no repeated identical tool-and-argument pair within that node attempt. This does not imply every call was necessary: paraphrased requests and redundant status checks are not counted by exact matching.
- The other three were task 248's three whole-case attempts. Each repeated one identical speed-test request after different device repairs. For example, attempt 3 retested after enabling roaming and again after enabling mobile data. These were checks of changed state, not an unchanged request loop.
- There was real wasted dialogue. Task 2089's third attempt spent nine customer exchanges on SIM/power-off/restart negotiation before the SIM was reseated. Several tasks repeated a multi-action instruction after the customer requested one action at a time. These delays contributed to the budget pressure, even though the procedures later progressed.
- Later node attempts contained 57 tool replies saying the customer was no longer available. Those calls could not make progress because the budget was already exhausted. Two of the 23 recursion errors occurred in second node attempts, each containing four such unavailable replies. These later limit failures do include futile repetition.
- Repeated successful refuels occurred in three whole-case executions: task 248 attempt 3, and task 2279 attempts 2 and 3. Each executed the same 2 GB write twice across a node-retry boundary. The initial report highlighted the two terminal executions; the expanded audit also found task 2279 attempt 2.

The evidence supports increasing the limits as a bounded diagnostic change: the first interruption usually cut off a progressing repair workflow. It does not support treating more budget as a complete fix for repeated writes, unavailable-customer loops, or inefficient device instructions. With the observed model/middleware pattern, 80 internal graph steps permit roughly 26 tool exchanges rather than the previous 16; long MMS procedures can still exceed that, and completing the structured node result also consumes steps. This estimate is not a new live-run result.

After this audit, the requested changes were applied: the tau2 customer-call default is 40 and the executor node recursion limit is 80. The separate customer tool-loop limit remains 20 per response. The executor change is limited to the existing numeric constant; retry behavior and graph topology were not changed.

The [subsequent run's settings](../../../benchmark/results/tau2_test/eval_20260912_170816_0001/run_settings.json) use the existing per-role model overrides: agent and judge remain `openai/gpt-5.6-luna`, while the simulator is `anthropic/claude-sonnet-5`, all through OpenRouter. They retain the same 40 test tasks per domain, five workers, and at most two fresh retries. That batch later completed; its outcomes and remaining issues are in the [simulator diagnosis](2026-09-12-simulator-diagnosis.md). The node limit is recorded and checked before execution.

The per-run batch and progress scripts were subsequently replaced by [the shared experiment CLI](../experiments.md) and removed during cleanup. Both completed test runs and the stopped full-split run retain their settings, summaries, all attempts, logs, and workspaces. The latest run also retains its offline verification script. These are local result artifacts, not checked-in scripts or regenerated scores.
