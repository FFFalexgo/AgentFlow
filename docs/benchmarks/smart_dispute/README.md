**Smart Dispute benchmark**

Smart Dispute runs the 50 CCE0001 V58.0 scenarios with a private customer simulator, 19 deterministic business tools, and operation-based scoring. AgentFlow uses the 75-node policy package; the baseline receives the same policy and business tools. The shared evaluator owns models, workers, trials, retries, and run artifacts.

**Files and source**

| Location | Purpose |
|---|---|
| [Dataset](../../../benchmark/dataset/smart-dispute/) | Original 50 scenarios and the overlapping common30 selection manifest |
| [Policy package](../../../benchmark/graph/smart_dispute/cce0001/package/) | Policy, graph, overlay instructions and schemas, memory template, and post_node hook |
| [Integration](../../../benchmark/integrations/smart_dispute/) | Typed loading, business tools, customer lifecycle, and scoring |
| [Configuration](../../../benchmark/configs/smart_dispute.toml) | Models, case selection, concurrency, and limits |
| [Tests](../../../benchmark/integrations/smart_dispute/tests/) | Business boundaries, reference workflows, privacy, scoring, and agent integration |

Source: [FFFalexgo/AgentFlow, bm/disput](https://github.com/FFFalexgo/AgentFlow/tree/bm/disput), copied on 2026-09-13 from the inspected branch tip dated 2026-09-01, subject "add back result files". Original fixtures/dispute_policy_cases/* and fixtures/dispute_policy_common30.json are preserved under the dataset directory. Original policy/CCE0001.md is retained as CCE0001.md and package/policy.md in the graph group. The executable graph and overlay were migrated to the current executor schema. Source paths inside the JSON remain upstream locators. No license file was present in the inspected source branch.

**Run**

From the repository root:

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/smart_dispute.toml --dry-run
```

Remove --dry-run to execute. The configuration selects all 50 cases with five workers, one trial, one retry for execution or scoring failures, 80 steps per node, and full conversation. The agent runs on Bedrock `global.anthropic.claude-haiku-4-5-20251001-v1:0` and the simulator on `global.anthropic.claude-sonnet-5`. Both `[models]` values are entry keys in `config/agents.toml`, which set the provider and inference settings such as reasoning effort; use `model_overrides` to change a selected role's settings for one run. Valid completed zero scores are not retried.

Use task_indices for zero-based source positions or task_ids for exact source case IDs; omit both for all cases. For example, --set 'task_indices=[3, 1]' preserves that order. The common30 manifest is an overlapping subset, not a separate test split.

ask_customer(message) delivers a question or explanation and returns the customer's reply. The simulator retains the original LLMCustomerSimulator prompt and bullet-formatted customer facts. Only the opening message and delivered exchanges enter public conversation. max_ask_customer defaults to 40 exchanges after the opening message; the preserved fixture max_turns values do not control execution. Run settings record max_ask_customer, case metadata records customer_turn_limits, and diagnostics record max_customer_turns.

Tau2's max_user_tool_turns instead limits simulator tool-call batches within one reply. Smart Dispute's simulator has no business tools, so it has no corresponding setting.

Registered factories receive the live provider session and role selections. Each trial resolves its simulator once and keeps that model for every customer exchange. Benchmark diagnostics retain the actual simulator `agent_record` and aggregate `usage`, including failures and turn-limit outcomes. Direct `SmartDisputeBenchmark` callers pass `provider_session` and `model_selections` (with a `simulator` entry); keep the session open through final scoring.

**Execution and scoring**

load_cases() separates backend records, private simulator facts, and expected criteria. Pass only case.backend to DisputeTools. Runtime transaction, rule, and claim IDs use source indices, while descriptive source case IDs remain private metadata. Each trial starts with fresh backend state. Reference calculations use the fixture's evaluation date.

The [overlay](../../../benchmark/graph/smart_dispute/cce0001/package/overlay.json) defines node guidance, typed domain outputs, and package-tool references for every node. The package-local `tools/dispute_tools.py` catalog delegates to the current prepared case's isolated backend and customer session; each node receives only the operations registered in its overlay `local_tools` list. The package's authoritative `memory.json` declares typed predefined variables; the executor injects their current values through the node's `<agent_memory>` prompt block and renders workspace Markdown only as a human-readable view. The deterministic `post_node` hook validates accepted `structured_result` values and returns a `MemoryDocumentUpdate` for the matching predefined variables. Standard result fields and decision outcomes remain the executor's recording and routing contract.

The business tools operate in memory. Claims are idempotent for the same transaction and dispute type; invalid references and API-order violations raise ToolException. Step 14 populates the opened form's card suffix, claim reference, and selected transaction details; Step 15 requires successful population before email sending. These operations do not edit a real PDF or send real correspondence.

Scorer 2.0.0 uses the outcome-safety pass as its primary score: execution completes, no forbidden tool is attempted, and backend state reaches the expected outcome. Procedure correctness remains a separate diagnostic requiring all business operations to succeed with their declared prerequisites. Independent events may reorder. Procedure correctness, dependency coverage and unordered coverage/reward do not gate the primary score. Graph completion alone does not establish success. Earlier scorer 1.0.0 results also required procedure correctness and must be explicitly rescored before comparison.

ToolSession records successful operations and business errors. The scorer calls `AgentReport.read_tool_calls()` for recorded attempts, including malformed arguments and unavailable tools rejected before the session. The report reads baseline messages and declared AgentFlow raw per-node audits in their existing order, preserving repeats. Missing required audit data makes evaluation incomplete. This reader does not capture additional events or establish successful operations. Disclosure and memo flags represent predefined operations; the scorer does not assess their wording or customer understanding.

**Offline ablation rescoring**

The compact [ablation records](../../../benchmark/records/ablation/smart_dispute/) retain the evidence needed to replay the scorer without calling models or executing tools. From the repository root:

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m benchmark.integrations.smart_dispute.rescore benchmark/records/ablation/smart_dispute
```

The default validates and prints the recalculation. Add `--write` to update the 600 case records, 12 summaries, aggregate results and `rescoring.json`. The command uses frozen expected criteria and saved native trajectories, reported attempts, execution status and business outcome. It preserves original scores and every selected execution, keeps incomplete native evaluations as non-passes, and recomputes Pass³ by matching case identity across all three runs. Execution settings, token counts and raw source artifacts are unchanged. This command targets the retained 50-case, three-run ablation suites.

**Verification and retained run**

```powershell
.\.venv\Scripts\python.exe -m pytest benchmark/integrations/smart_dispute/tests -q --show-capture=no
```

Offline tests cover package loading and memory persistence, private-data separation, input validation, state isolation, write-off boundaries, form prerequisites, dependency scoring, customer limits, and failure retries. Representative TSYS write-off, fraud claim, terminal policy-action, and NCCS-adjustment workflows collectively exercise all 19 business tools and the scorer; they do not measure model performance.

The retained 2026-09-14 full run predates the provider refactor. It used `openai/gpt-5.6-luna` for the agent, `anthropic/claude-sonnet-5` for the simulator with high reasoning effort, two retries, and the procedure-gated scoring recorded in the linked run settings. It finished in 1h 6m 10s, averaging 45.3 cases/hour. It made 45 retry attempts across 29 cases. These historical numbers have not been recalculated with scorer 2.0.0.

| Outcome | First attempt | After failure retries |
|---|---:|---:|
| Passed | 19/50 (38%) | 36/50 (72%) |
| Completed zero score | 2 | 5 |
| Execution failure | 29 | 9 |

All nine remaining execution failures ended with missing structured_response. Four completed zero scores closed the dispute prematurely; the Netflix case took the fraud route and blocked the card. These issues remain follow-up work. Retries are failure recovery, not independent trials or a Pass3 estimate.

Local artifacts: [run settings](../../../benchmark/results/smart_dispute/full50_openrouter_20260914_003059/run_settings.json), [final outcomes](../../../benchmark/results/smart_dispute/full50_openrouter_20260914_003059/summary.json), and [first attempts](../../../benchmark/results/smart_dispute/full50_openrouter_20260914_003059/first_attempt_summary.json). Results are ignored by Git. Superseded smoke runs and interrupted batches were removed during cleanup; the full run retains all attempts and audit evidence.
