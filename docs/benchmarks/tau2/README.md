# Tau2 full reward integration

The integration supplies real retail/account/device functions to AgentFlow and scores their completed case-local state. It uses the existing shared evaluator loop and result writer. Native support covers retail and telecom text tasks.

## Latest verification: 2026-09-12

The [40-retail/40-telecom rerun](../../../benchmark/results/tau2_test/eval_20260912_170816_0001/verification.md) saved 80 complete terminal evaluations from 81 attempts. Telecom earned full reward on 39/40 tasks (97.5%); retail earned full reward on 27/40 (67.5%) and action reward on 22/40 (55%). All 1,082 native domain calls had paired results. Agent and judge used OpenRouter Luna; the simulator used Sonnet 5, with customer/node limits of 40/80. Both simulator and limits changed from the earlier batch, so this comparison does not isolate a simulator effect.

The [diagnosis and seven targeted reruns](2026-09-12-simulator-diagnosis.md) exercised the new shared batch CLI with complete scoring, 60 paired native calls, and no node errors. Remaining agent, simulator, and scenario/reference issues are documented there; successful retries do not establish a behavioral fix. These selected diagnostic cases are separate from full-split performance results.

All 220 relevant offline tests and the standard batch CLI dry-run passed. Use [the checked-in configuration and command](../experiments.md) for future batches. Historical development acceptance below predates this evidence. Full result artifacts remain local under `benchmark/results/`; the reports link to that retained data.

## Run a benchmark

```python
from benchmark.integrations.tau2 import Tau2Benchmark, Tau2Config
from evaluator import AgentFlow, save_run_results

benchmark = Tau2Benchmark(
    Tau2Config(domain="retail", task_ids=("0", "1"), task_split="base"),
    chat_model=customer_model,
    judge_model=judge_model,
)
agent = AgentFlow(package, model=agent_model, profile_key=provider_profile)
run = await benchmark.evaluate(agent)
save_run_results(run, output_dir, provenance)
```

Agent, customer, and judge models are caller-owned LangChain `BaseChatModel` instances. The caller closes their clients. Telecom customer models must support `bind_tools` when the selected task permits customer tools. The judge is required for active, nonempty NL assertions. The integration accepts model objects directly.

Tau2 always initializes domain state, exposes benchmark tools, and computes native reward. The former `communication_smoke` mode and the `Tau2Config.scoring_mode` argument are removed. Remove that argument from existing callers; a quick run selects fewer tasks through the same native path. `max_ask_customer` defaults to 40; `max_user_tool_turns` defaults to 20 per customer response; `num_trials` defaults to 1. Task selection preserves source indices and requested ID order. AgentFlow separately allows 80 internal graph steps per node attempt, including model and middleware steps; this is not a budget of 80 domain calls.

## Execution and scoring

`Tau2PreparedCase` owns fresh databases, concrete tool objects, and the delivered conversation. The `TOOL_CLASSES` mapping in integration `tools.py` points each domain/role at its original source module and class. Discovery uses tau2's existing `@is_tool` markers. Discovery derives schemas from those methods without a second function-name list. Retail has 16 agent tools; telecom has 13 agent tools and 30 customer tools. Setup/assertion helpers are private. A task's `user_tools` restriction applies only to customer tools: null allows all, an empty list allows none.

Tool and data-model code executes directly from `benchmark/dataset/tau2/src/tau2/domains/`. `TAU2_SOURCE_ROOT` can select another source directory containing the `tau2` package; that checkout needs the import changes and standalone telecom synchronization extraction described below. The source root is added to Python's normal import path. For example, retail agent tools resolve to `tau2.domains.retail.tools:RetailTools`. There is no duplicate domain implementation under the integration.

Agent calls and customer device calls execute serially against live state. Telecom synchronization updates account-derived device surroundings and payment requests. Business validation errors are recorded as tool errors; unexpected execution errors make evaluation incomplete. Customer stop tokens prevent further tool writes. Interrupted attempts start again with fresh databases and conversations; no checkpoint, restoration, or actual-trajectory replay exists.

`Tau2PreparedCase` owns one shared `ToolSession` for live domain calls and the transcript. The session indexes the case-bound tools by role, validates arguments, executes serially, preserves call grouping, and freezes results. Agent wrappers generate IDs; customer calls retain the model's original IDs. Tau2's `_bind_domain_tool` translates native business `ValueError` exceptions into recoverable `ToolException` results and synchronizes telecom in `finally`. `_check_interaction` supplies the session's availability check after customer stops/limits. Customer tools never enter the agent's tool list.

`UserSimulator` subclasses the shared `ModelConversation` from `evaluator.interaction`, supplying native guidelines, scenario text, assistant/user role mapping, stop markers, and the existing exhaustion message. Model invocation, context management, tool-result messages, and tool-turn limits live in the evaluator. Tool execution, conversation records, and serialization come from `evaluator.tools`; the former integration `models.py` is removed. State initialization, reference calculation, scoring, and native completeness rules remain in tau2.

`Tau2PreparedCase.text` supplies only a brief domain task description and the `ask_customer` instruction; it does not read or include policy files. Its `conversation()` projects delivered assistant/customer speech from the existing transcript, including initial history, greeting, opening, and later exchanges. Device tool results and intermediate simulator tool-call text remain private. AgentFlow receives task text and public dialogue through an evaluator-owned node executor subclass, using the existing `run_attempt(messages=...)` API. Its `conversation_mode` selects full dialogue or the latest user message at each node attempt. The baseline consumes the full initial dialogue and retains later tool exchanges. Policy rules come from AgentFlow's graph or the baseline's configured system prompt. Scoring retains the complete native trajectory. See [public conversation input](../../evaluator/README.md#public-conversation-input).

```mermaid
flowchart TD
    C["PreparedCase.tools: bound EvaluatorTool values"] --> B["AgentFlow.run: build_base_tools"]
    B --> N["Existing coordinator and NodeExecutor"]
    N --> A["Agent calls a domain tool"]
    A --> W["ToolSession wrapper supplies call identity"]
    W --> E["Case-owned ToolSession: validate, execute, record"]
    E --> F["Tau2 callable: native function and synchronization"]
    N --> Q["Agent calls ask_customer"]
    Q --> S["UserSimulator: shared ModelConversation loop"]
    S -->|customer tool turn| E
    E -->|tool results| S
    E -->|result text| N
    S -->|customer reply| N
```

This uses the existing evaluator-to-executor bridge: `AgentFlow` passes converted, already-bound tools through `NodeExecutor.additional_tool_list`. The callable retains its case ownership; neither the database nor scoring inputs are passed to the executor. Node-specific tool selection remains a future executor feature; this integration does not change graph/overlay schemas or node execution.

Scoring consumes canonical serialized final databases, assertion outcomes, and recorded conversation/tool calls. A separate fresh initialization followed by private reference actions produces the expected database. Actual and reference execution share the same business functions. Reference-action failures retain the state reached and continue, as in the selected tau2 evaluator.

Reward follows `reward_basis`: DB, environment assertions, actions, communication, and model-judged NL assertions. The environment reward combines the selected DB/assertion checks and is multiplied once. `db_reward` remains the historical alias for that combined environment reward; `db_match` reports the raw comparison. Action matching retains tau2's predicted-argument subset behavior. Communication checks only delivered assistant text, including nonempty `AgentReport.output` once; executor memory is not customer communication.

`BenchmarkResult` holds the score directly. `score_task` returns calculated component rewards, ordered checks, completeness, and scoring diagnostics. `Tau2Benchmark.finalize_result` completes every outcome, including success: it fills unevaluated components with null, attaches the active `reward_basis`, and serializes the available trajectory. Calculated values and partial checks override defaults. Direct scorer calls do not produce the complete persisted record; use `benchmark.evaluate(agent)` to include shared identity and finalization.

A scoring failure has a zero placeholder, `evaluation_error`, and completeness false; it is not a valid native zero. Premature termination is a valid native zero and stays complete after finalization. `Tau2Benchmark.native_ids` supplies task ID, source index, and trial before preparation. The shared loop opens each returned case, finalizes its result once, and closes it. Opening failures retain the available conversation; preparation failures have an empty trajectory without reading invalid criteria. Tau2 inherits `Benchmark.evaluate`; neither the benchmark nor its runners track attempts or repair a completed batch. Direct callers of `prepare_case` must call `prepared.open()` before interaction and `prepared.close()` afterward.

Native scoring diagnostics include the versioned conversation/tool trajectory and failure phase/type. They exclude reference databases, reference-action arguments, assertion text, judge explanations, raw provider errors, and private simulator prompts. The bridge and built-in baseline capture exceptions as phase/type without exception text. Custom agents must return diagnostics safe to persist; their reports remain agent-owned. Caller provenance should identify source/data revision, model settings, graph package/migration, split/IDs, and limits.

## Why telecom needs synchronization

Telecom text tasks simulate two sides of customer support. `TelecomTools` changes the carrier account, such as service status, data allowance, and permission to roam. `TelecomUserTools` changes the customer's imaginary phone, such as airplane mode and the phone's roaming switch. Both belong to one prepared case but hold separate databases. There is no real phone or voice processing.

The phone's connectivity calculations read its `surroundings` fields. When the agent enables roaming on the account, synchronization copies that carrier permission into `surroundings.roaming_allowed`. It does not switch on roaming in phone settings; the customer must do that through their own tool. Without synchronization, subsequent device tools and state assertions would see stale account conditions.

[`sync_telecom(agent_tools, user_tools)`](../../../benchmark/dataset/tau2/src/tau2/domains/telecom/sync.py) is automatic case execution behavior. Neither model receives it in its tool list or chooses when to call it. `initialize_state` calls it after setup calls and at the end of initialization. `Tau2PreparedCase` calls it after every executed telecom domain tool, for either role, before the next call or scoring. It also runs when a tool raises after mutating state. Private reference actions use the same function on their own independent tool objects.

| Direction | State propagated |
|---|---|
| Account to phone surroundings | Active service, carrier roaming permission, and whether usage has reached the plan allowance plus purchased extra data |
| Account to customer | The first bill awaiting payment, when there is no current payment request |
| Customer to account | A completed customer payment marks its account bill paid before exposing another request |

Upstream defines these rules as the instance method `TelecomEnvironment.sync_tools(self)`. Its only dependencies on `self` are `self.tools` and `self.user_tools`. We extract that method into `tau2/domains/telecom/sync.py`, replacing those attributes with explicit arguments and retaining its branches, update order, and errors. This is a documented adaptation of the source snapshot, not an existing upstream standalone API. Importing the original class just to call its method would still import the Environment module and its dependencies. The standalone function imports only domain tools/models, so the integration neither imports nor constructs `TelecomEnvironment`. The integration owns when to synchronize; the extracted tau2 domain function owns what synchronization does. The former integration `telecom/sync.py` is removed.

## Experiments and tests

For configurable batches, use [the experiment CLI](../experiments.md). The standard command is `.\.venv\Scripts\python.exe -m benchmark.experiments --config benchmark/configs/tau2_test.toml` after setting `PYTHONPATH=src`. It selects both complete test splits and saves every retry attempt; no per-run Python driver is needed.

[benchmark/experiments.py](../../../benchmark/experiments.py) runs any implementation of the shared `Benchmark` contract. Its `run()` accepts named groups of functions that construct fresh benchmarks from worker-owned models, the evaluator's `ModelProvider` service, an output directory, and loaded graphs for AgentFlow. It handles concurrency, agent selection, and persistence without interpreting task data or scores. [tau2/experiments.py](../../../benchmark/integrations/tau2/experiments.py) prepares caller-selected tau2 tasks, judge preflight, and provenance. Model construction, authentication settings, and client cleanup belong to [the evaluator service](../../evaluator/README.md#model-setup-and-graph-loading).

This example runs the full retail `base` split using live models. Supply `task_ids` to select a subset and `num_trials` to control repetitions.

```python
from pathlib import Path
from evaluator import ModelProvider, PolicyGraph, create_eval_run_dir
from benchmark.experiments import run
from benchmark.integrations.tau2 import Tau2Config
from benchmark.integrations.tau2.experiments import load_baseline_prompt, prepare

provider = ModelProvider("codex")  # Change to "aws" for Bedrock.
graph = PolicyGraph.load(Path("benchmark/graph/tau2/retail/package"))
output = create_eval_run_dir("tau2")
configs = [Tau2Config(domain="retail", task_split="base")]
groups, provenance = prepare(configs, provider, output)
baseline_prompts = {config.domain: load_baseline_prompt(config) for config in configs}
summary = run(
    groups, provider, output, graphs={"retail": graph},
    agents=("agentflow", "baseline"), workers=2,
    baseline_prompt=baseline_prompts, provenance=provenance,
    conversation_mode="full",
)
```

`ModelProvider()` without a selection reads `provider` from `config/agents.toml`. Role model defaults come from `agents.executor.models.<provider>`, and Codex reasoning uses `agents.executor.reasoning.codex`. Override individual roles with `model_ids={"judge": "your-judge-model"}` or reasoning with `reasoning_effort="low"`. Existing AWS connection and authentication settings apply. The benchmark itself still accepts ordinary caller-owned LangChain models.

Select tasks, split, trial count, and customer limits through `Tau2Config`. AgentFlow is the default architecture; use `agents=("baseline",)` without graphs for a baseline-only run, or include both names to compare them. AgentFlow follows its policy graph; baseline policy is supplied explicitly as its system prompt. `load_baseline_prompt(config)` combines the interaction instructions with retail `policy.md` or telecom `main_policy.md` and `tech_support_manual.md`, respecting `dataset_root`. Existing callers that used only `BASELINE_PROMPT` must use this loader or supply their own complete policy prompt. AgentFlow-only runs need not load baseline prompts. Both architectures receive the real tools, customer simulator, and native scorer. `workers` defaults to five and `max_steps` defaults to 200 for DeepAgent. Each worker opens private role models for one task's serial trials; every trial starts with fresh state and conversations. Agent/domain groups run sequentially, and results retain selection order.

Tau2's `prepare()` validates task selections and required roles before opening clients, and probes the judge once when selected tasks require NL assertions. It returns one constructor per task, retaining its configured serial trials, plus provenance keyed by domain. This preflight can make a judge call and write `judge_probe.json`; the shared `run()` then validates its own scheduling/agent arguments and executes the constructors. Graphs are loaded by the caller before execution. On Windows, AgentFlow receives an extended-length workspace path for long telecom IDs. Case records and per-group summaries live under `<output>/<agent>/<domain>/`, with a combined `<output>/summary.json`. Existing experiment summaries and case records are rejected. AgentFlow workspaces sit inside each group. Saved provenance includes resolved provider/role models, limits, trials, workers, duration, graph path, and source/data settings. Callers can extend the returned per-domain provenance before `run()`.

A valid native zero is a complete evaluation. `run()` returns all saved outcomes; inspect `score_components["native_evaluation_complete"]` to distinguish incomplete scoring. Setup and persistence errors propagate. Call `prepare()` and `run()` from Python with your experiment settings as above. There is no executable acceptance example or built-in fixture batch.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evaluator benchmark/integrations/tau2/tests -q --show-capture=no
```

Use the existing development dependencies: `.\.venv\Scripts\python.exe -m pip install --group dev`. Tau2 adds no dependency group or extra runtime requirements. The default suite is offline. [Model service tests](../../../tests/evaluator/test_providers.py) cover Codex/AWS configuration, private scopes, and cleanup on success and failure. [Tau2 experiment tests](../../../benchmark/integrations/tau2/tests/test_experiments.py) cover trials, graph loading, native tools, judge preflight, and ordered persistence using scripted models.

Live experiments use the Python API above, with provider/model settings from `config/agents.toml` or explicit `ModelProvider` arguments. Select domains through the configurations passed to `prepare()`. Inspect the saved summary for all requested outcomes, including failures; agent success on every task is not required. Report scripted reference tests and live agent outcomes separately.

[experiments.py](../../../benchmark/integrations/tau2/experiments.py) records `SOURCE_REVISION` for provenance. Test case IDs belong in the tests; experiment selections come from the caller.

The [retail](../../../benchmark/graph/tau2/retail/package/graph.json) and [telecom](../../../benchmark/graph/tau2/telecom/package/graph.json) packages are the authoritative domain packages. Retail `handle_retail_requests.control.on_missing_input` is `fail`: unresolved required input or an agent-reported `missing_input` ends the run as failed. Its empty overlay was removed when the graph changed. Telecom retains its existing controls and overlay. Experiments load these packages directly and record their paths as `graph_package`; runs do not migrate or copy packages into result directories.

## Source and adaptations

Source: [Sierra Research tau2-bench, revision 672227c6b6676edc20d57ea53b7000262aae77b9](https://github.com/sierra-research/tau2-bench/tree/672227c6b6676edc20d57ea53b7000262aae77b9), MIT, copyright 2025 Sierra Research. The reused source and required data were compared directly with that revision on 2026-09-10. The [license](../../../benchmark/integrations/tau2/LICENSE) is retained beside the integration.

| Source under `src/tau2/` | Local use and adaptations |
|---|---|
| `domains/retail/data_model.py`, `tools.py`, `utils.py` | Import the original files directly, including their existing database classes, toolkit base, decorators, and helpers. Retail business methods are unchanged. |
| `domains/telecom/data_model.py`, `tools.py`, `user_data_model.py`, `user_tools.py`, `utils.py` | Import directly, preserving nested model-update semantics and the benchmark date of 2025-02-25. Retain the case-isolation fix in the source `user_tools.py`: copy mutable VPN defaults when assigning them to a device. |
| `__init__.py`, `environment/db.py`, `environment/tool.py`, `environment/toolkit.py`, `utils/` | Comment out eager package exports so domain imports do not load the runner, Environment, simulator, registry, or voice packages. Reuse the tool/database support classes. Use standard-library logging instead of Loguru, a recursive dictionary merge instead of Addict, and `tomllib` for TOML reads. Disable import-time dotenv loading. Defer optional `docstring_parser`, YAML/TOML-writing, and DeepDiff imports to their unused upstream helpers. Comments identify these adaptations. |
| `data_model/tasks.py` | Validate source-shaped typed mappings in `dataset.py`; preserve null/default criteria and action comparison semantics without a second task hierarchy. |
| `evaluator/evaluator.py`, `evaluator_env.py`, `evaluator_action.py`, `evaluator_communicate.py`, `evaluator_nl_assertions.py` | Adapt text comparisons and aggregation into `scoring.py`; retain the NL prompt and transcript formatting, inject the caller's model, and require exact, strictly typed judge coverage. Return the existing shared result type. |
| `domains/telecom/environment.py::TelecomEnvironment.sync_tools` | Extract the method into domain-source `domains/telecom/sync.py::sync_telecom(agent_tools, user_tools)`. Replace only the two `self` tool attributes with arguments, add typing/documentation, and preserve the rule body. Import this function directly; do not import the Environment module or keep an integration duplicate. |

Required task, policy, database, split, and simulator-guideline data remain under `benchmark/dataset/tau2/data/tau2/` with their original formats. The required domain source files, supporting import files, and upstream license are allowlisted in `.gitignore` at their original locations. Other upstream source remains ignored. The integration imports the local tau2 domain package, including its toolkit and database support, while excluding its Environment, simulator, registry, LLM utilities, runner, orchestrator, and voice modules. Scoring and the shared evaluator remain independent of domain execution. Original upstream helpers for YAML I/O, TOML writing, docstring parsing, and dictionary diffs still require their optional libraries when called directly; native benchmark execution does not use those helpers.

The source initialization helper aliases agent/customer databases when applying patches. This integration deliberately keeps the two domain schemas separate as required by the plan. Assertion helpers are checked for read-only behavior and observe live state directly. The source evaluator's actual-run replay is replaced by final-state reads; synchronization is explicit after executed/setup calls and reference actions. Database equality uses the source's sorted-key/default-string representation directly, without a digest or UUID normalization.

## Limitations and outcomes

The ten cases are development fixtures, not held-out performance evidence. Retail cases 2–4 contain a reference lookup for a missing product; reference execution records the action index/error type and continues with later actions. Telecom fixtures include customer device operations and connectivity/speed assertions. Independently generated bill IDs retain the source comparison behavior; these ten fixtures do not generate bills.

Tool-call initialization history, audio variants, and domains beyond retail/telecom are unsupported. Text-only initial history is supported. Simulator seeds are not synthesized; unsupported seed settings are recorded as null. Caller model availability and failures remain visible in outcomes. AWS uses the same interfaces and is covered by offline model-message checks; a live AWS acceptance run is separate from the Codex batch.

### Historical development acceptance

The following ten-case Codex outcomes predate both direct domain-source imports and the retail missing-input control change to `fail`. That exact development batch has not been rerun; the later test-split runs are described above. The first Codex batch saved all ten outcomes: retail 0–4 each scored 1.0; the five telecom cases failed before agent execution because their long task IDs exceeded ordinary Windows workspace paths. Those failures are preserved in [the original summary](../../../runtime/tau2_native_20260910_135518/summary.json). The [telecom retry](../../../runtime/tau2_native_20260910_140949/summary.json) ran with extended-length workspace paths. Three blocked reports initially had their valid native zeros mislabeled incomplete; the postprocessing fix was verified offline and their termination scores were recalculated without tool/model calls. Both original batches remain unchanged.

For retail IDs 0–4, `origin/feat/tau2` at revision `e0345f1f27283762a6228e6009b892a3cac6710d` contains `scripts/tau-bench/retail/results-10/our-agent/summary.json`. Its DB/action pairs are `(1,1), (1,1), (1,0), (1,0), (1,0)`, exactly matching this batch. The new full rewards are all 1.0: ACTION is diagnostic for these fixtures, while DB and NL gate the total. The archive does not record the upstream source revision or complete model settings, so this is a matching-task field comparison, not a controlled performance comparison. No matching archived telecom summary was present in that inspected ref.

Offline verification: all ten scripted reference cases pass native state/action/communication checks with scripted judges. Omitting required writes fails the state checks. Live model judgments are reported separately from these scripted results.


The [final ten-case summary](../../../runtime/tau2_native_20260910_final/summary.json) contains five retail and five telecom records with complete native evaluation. Models were Codex `gpt-5.6-luna` for agent, customer, and judge, with reasoning effort `low`. The judge availability/schema probe passed. These are development-fixture outcomes.

| Domain | Source index / task ID | Agent status | Native reward |
|---|---|---|---|
| retail | 0 / `0` | completed | 1.0 |
| retail | 1 / `1` | completed | 1.0 |
| retail | 2 / `2` | completed | 1.0 |
| retail | 3 / `3` | completed | 1.0 |
| retail | 4 / `4` | completed | 1.0 |
| telecom | 8 | blocked | 0.0 |
| telecom | 11 | blocked | 0.0 |
| telecom | 13 | blocked | 0.0 |
| telecom | 17 | completed | 1.0 |
| telecom | 18 | blocked after customer stop | 1.0 |

Telecom indices map to the explicit full task IDs in the saved records. The three zeros are premature graph termination, not scoring failures. Case 18 satisfies the state assertions and has customer termination before the graph's blocked result, so native termination precedence gives reward 1.0. Agent status and native reward are intentionally separate.

Verification on 2026-09-10: **163 offline tests passed**, with the two live domain tests excluded. The original ten-case Codex batch and the five-case telecom retry completed and saved their outcomes. Final consolidation used `save_run_results` and `save_summary`, retaining original execution IDs and artifact links; it neither replayed tools nor regenerated model conversations. Live AWS acceptance was not run.

After direct source imports, dependency cleanup, and acceptance consolidation, **167 offline tests passed**, with the two live domain tests excluded. Checks verify the actual source filename of discovered functions, absence of excluded runtime and unnecessary dependency imports in a fresh process, nested-merge semantics, role coverage, case isolation, native scoring, and concurrent acceptance scheduling. Live acceptance was not rerun for this change; future acceptance records include `source_loading="direct"` and the selected source root.

After consolidating the experiment command and removing communication smoke scoring, **207 offline tests passed**, with the two live domain tests excluded. Codex and AWS check-only commands also passed without client creation or model calls. Live acceptance was not rerun for this refactor.

After moving model selection and cleanup into the evaluator service, exposing the existing graph loader, and replacing CLI configuration with Python arguments, **212 offline suite tests passed**, with the two live tests excluded. An additional regression test passed after adding rejection of removed CLI flags before model setup. Tests exercise the existing Codex/AWS constructor boundaries with scripted clients; no live acceptance or model calls were made for these changes.
