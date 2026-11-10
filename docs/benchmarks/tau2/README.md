# Tau2 full reward integration

The integration supplies native retail/account/device functions to AgentFlow and the DeepAgent baseline, and scores their case-local state. It uses the existing shared evaluator loop and result writer. Supported domains are retail and telecom text tasks.

## Run a benchmark

```python
from benchmark.integrations.tau2 import Tau2Benchmark, Tau2Config
from evaluator import AgentFlow, save_run_results
from provider import ModelSelection

benchmark = Tau2Benchmark(
    Tau2Config(domain="retail", task_ids=("0", "1"), task_split="base"),
    provider_session=session,
    model_selections={"simulator": ModelSelection("others"), "judge": ModelSelection("others", "judge-model")},
)
agent = AgentFlow(package, provider_session=session)
run = await benchmark.evaluate(agent)
save_run_results(run, output_dir, provenance)
```

The agent, customer simulator, and judge all run on models from one open provider session (`provider_session=session`), kept open through scoring. The simulator selection is required; the judge selection is required for active, nonempty NL assertions. Telecom customer models must support `bind_tools` when the selected task permits customer tools.

The registered evaluator passes its session and role selections to every factory. Each simulator trial and each scoring judge resolves its model once, in its own scope. Model records and usage are retained separately under simulator/judge benchmark diagnostics. Preflight resolves only the judge and writes a separate attributed `judge_probe.json`, including invalid response usage before propagating failure.

Tau2 always initializes domain state, exposes benchmark tools, and computes native reward. A quick run selects fewer tasks through the same native path. `max_ask_customer` defaults to 40; `max_user_tool_turns` defaults to 20 per customer response; `num_trials` defaults to 1. Task selection preserves source indices and requested ID order. AgentFlow separately allows 80 internal graph steps per node attempt, including model and middleware steps; this is not a budget of 80 domain calls.

## Execution and scoring

`Tau2PreparedCase` owns fresh databases, concrete tool objects, and the delivered conversation. The `TOOL_CLASSES` mapping in integration `tools.py` points each domain/role at its original source module and class. Discovery uses tau2's existing `@is_tool` markers. Discovery derives schemas from those methods without a second function-name list. Retail has 16 agent tools; telecom has 13 agent tools and 30 customer tools. Setup/assertion helpers are private. A task's `user_tools` restriction applies only to customer tools: null allows all, an empty list allows none.

Tool and data-model code executes directly from `benchmark/dataset/tau2/src/tau2/domains/`. `TAU2_SOURCE_ROOT` can select another source directory containing the `tau2` package; that checkout needs the import changes and standalone telecom synchronization extraction described below. The source root is added to Python's normal import path. For example, retail agent tools resolve to `tau2.domains.retail.tools:RetailTools`. There is no duplicate domain implementation under the integration.

Agent calls and customer device calls execute serially against live state. Telecom synchronization updates account-derived device surroundings and payment requests. Business validation errors are recorded as tool errors; unexpected execution errors make evaluation incomplete. Customer stop tokens prevent further tool writes. Interrupted attempts start again with fresh databases and conversations; no checkpoint, restoration, or actual-trajectory replay exists.

`Tau2PreparedCase` owns one shared `ToolSession` for live domain calls and the transcript. The session indexes the case-bound tools by role, validates arguments, executes serially, preserves call grouping, and freezes results. Agent wrappers generate IDs; customer calls retain the model's original IDs. Tau2's `_bind_domain_tool` translates native business `ValueError` exceptions into recoverable `ToolException` results and synchronizes telecom in `finally`. `_check_interaction` supplies the session's availability check after customer stops/limits. Customer tools never enter the agent's tool list.

`UserSimulator` subclasses the shared `ModelConversation` from `evaluator.interaction`, supplying native guidelines, scenario text, assistant/user role mapping, stop markers, and the exhaustion message. Model invocation, context management, tool-result messages, and tool-turn limits live in the evaluator. Tool execution, conversation records, and serialization come from `evaluator.tools`. State initialization, reference calculation, scoring, and native completeness rules belong to tau2.

`Tau2PreparedCase.customer_turn` exposes that simulator to continuous agents. Each assistant message produces one customer turn with `active`, `completed`, or `max_turns` status while retaining case-owned customer tool budgets, stop handling, and transcript recording.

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

`AgentFlow` passes converted, already-bound tools through `NodeExecutor.additional_tool_list`. The callable retains its case ownership; neither the database nor scoring inputs are passed to the executor. Every node receives the case's agent tool list; node-specific tool selection is unsupported.

Scoring consumes canonical serialized final databases, assertion outcomes, and recorded conversation/tool calls. A separate fresh initialization followed by private reference actions produces the expected database. Actual and reference execution share the same business functions. Reference-action failures retain the state reached and continue, as in the selected tau2 evaluator.

Reward follows `reward_basis`: DB, environment assertions, actions, communication, and model-judged NL assertions. The environment reward combines the selected DB/assertion checks and is multiplied once. `db_reward` reports that combined environment reward; `db_match` reports the raw comparison. Action matching retains tau2's predicted-argument subset behavior. Communication checks only delivered assistant text, including nonempty `AgentReport.output` once; executor memory is not customer communication.

`BenchmarkResult` holds the score directly. `score_task` returns calculated component rewards, ordered checks, completeness, and scoring diagnostics. `Tau2Benchmark.finalize_result` completes every outcome, including success: it fills unevaluated components with null, attaches the active `reward_basis`, and serializes the available trajectory. Calculated values and partial checks override defaults. Direct scorer calls do not produce the complete persisted record; use `benchmark.evaluate(agent)` to include shared identity and finalization.

A scoring failure has a zero placeholder, `evaluation_error`, and completeness false; it is not a valid native zero. Premature termination is a valid native zero and stays complete after finalization. `Tau2Benchmark.native_ids` supplies task ID, source index, and trial before preparation. The shared loop opens each returned case, finalizes its result once, and closes it. Opening failures retain the available conversation; preparation failures have an empty trajectory without reading invalid criteria. Tau2 inherits `Benchmark.evaluate`; neither the benchmark nor its runners track attempts or repair a completed batch. Direct callers of `prepare_case` must call `prepared.open()` before interaction and `prepared.close()` afterward.

Native scoring diagnostics include the versioned conversation/tool trajectory and failure phase/type. They exclude reference databases, reference-action arguments, assertion text, judge explanations, raw provider errors, and private simulator prompts. The bridge and built-in baseline capture exceptions as phase/type without exception text. Custom agents must return diagnostics safe to persist; their reports remain agent-owned. Caller provenance should identify source/data revision, model settings, graph package, split/IDs, and limits.

## Why telecom needs synchronization

Telecom text tasks simulate two sides of customer support. `TelecomTools` changes the carrier account, such as service status, data allowance, and permission to roam. `TelecomUserTools` changes the customer's imaginary phone, such as airplane mode and the phone's roaming switch. Both belong to one prepared case but hold separate databases. There is no real phone or voice processing.

The phone's connectivity calculations read its `surroundings` fields. When the agent enables roaming on the account, synchronization copies that carrier permission into `surroundings.roaming_allowed`. It does not switch on roaming in phone settings; the customer must do that through their own tool. Without synchronization, subsequent device tools and state assertions would see stale account conditions.

[`sync_telecom(agent_tools, user_tools)`](../../../benchmark/dataset/tau2/src/tau2/domains/telecom/sync.py) is automatic case execution behavior. Neither model receives it in its tool list or chooses when to call it. `initialize_state` calls it after setup calls and at the end of initialization. `Tau2PreparedCase` calls it after every executed telecom domain tool, for either role, before the next call or scoring. It also runs when a tool raises after mutating state. Private reference actions use the same function on their own independent tool objects.

| Direction | State propagated |
|---|---|
| Account to phone surroundings | Active service, carrier roaming permission, and whether usage has reached the plan allowance plus purchased extra data |
| Account to customer | The first bill awaiting payment, when there is no current payment request |
| Customer to account | A completed customer payment marks its account bill paid before exposing another request |

The standalone function in `tau2/domains/telecom/sync.py` is adapted from upstream `TelecomEnvironment.sync_tools(self)`. It accepts explicit tool arguments in place of `self.tools` and `self.user_tools`, preserving the branches, update order, and errors. It imports only domain tools/models, so the integration neither imports nor constructs `TelecomEnvironment`. The integration owns when to synchronize; the extracted tau2 domain function owns what synchronization does.

## Experiments and tests

For configurable batches, use [the evaluator CLI](../../evaluator/instructions.md). The standard command is `.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau2.toml` after setting `PYTHONPATH=src`. It selects both complete test splits and saves every retry attempt; no per-run Python driver is needed.

[Tau2Evaluator](../../../benchmark/integrations/tau2/evaluator.py) extends the shared [Evaluator](../../../src/evaluator/evaluator.py). It prepares native domain selections, fresh benchmark constructors, baseline policies, provenance, and the required judge probe. The base class owns configuration validation, graph/model setup, workers, retries, and saving outcomes.

This Python example runs the full retail base split with live models:

```python
from benchmark.integrations.tau2.evaluator import Tau2Evaluator

batch = Tau2Evaluator({
    "benchmark": "tau2",
    "models": {
        "agent": "global.anthropic.claude-haiku-4-5-20251001-v1:0",
        "simulator": "global.anthropic.claude-sonnet-5",
        "judge": "global.amazon.nova-2-lite-v1:0",
    },
    "domains": ["retail"],
    "split": "base",
    "agents": ["agentflow", "baseline"],
    "workers": 2,
    "max_retries": 0,
    "conversation_mode": "full",
})
batch.validate()  # Reads settings, tasks, and graphs without model calls or writes.
summary = batch.run()
```

The typed `Tau2EvaluatorConfig` adds domains, split, and customer limits to shared `EvaluatorConfig`. Supply task IDs or source indices for a subset; explicit selection requires one domain. Model IDs are supplied in `models`, keyed by the declared roles `agent`, `simulator`, and `judge`. Each value is an entry key in `config/agents.toml`, whose entry sets the provider and inference settings; there is no `provider` option. The agent uses the `executor` profile and the simulator and judge use `others`. A role left out uses its profile's default model, and `model_overrides` adjusts a selected role's settings for one run.

AgentFlow loads `graph_root/<domain>/package`; baseline receives tau2's native agent instructions and complete domain policy from `load_baseline_prompt()`. Telecom combines the main and technical-support policies in distinct policy sections. Both architectures use the integration's native domain tools, customer simulator, and adapted tau2 scoring. One worker pool spans all architectures/domains, preserving saved selection order. Every attempt has private models and fresh case state; independent trials remain serial within a task.

The retail and telecom baseline runs through [`BaselineDeepAgent`](../../../src/evaluator/baseline.py) in one continuous DeepAgent invocation with `tool_choice="auto"`. Only native agent tools are exposed. Assistant speech is delivered automatically to the customer simulator, and its public reply continues the same invocation. Unavailable tool calls return a tool error and allow continuation. Customer-device tools remain private to the simulator.

AgentFlow communicates through `ask_customer` and follows the selected graph's node controls. Both architectures share case-owned transcript recording, stop markers, and customer budgets. Their prompts, dialogue interfaces, and execution controls differ.

Required NL assertions trigger one judge probe before scheduling, saved separately in `judge_probe.json`. Scoring failures remain distinct from valid zero rewards. All attempts and ordered terminal outcomes use the shared writer. See [shared settings and artifacts](../../evaluator/instructions.md) for retry rules and failure handling.

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evaluator benchmark/integrations/tau2/tests -q --show-capture=no
```

Use the existing development dependencies: `.\.venv\Scripts\python.exe -m pip install --group dev`. Tau2 adds no dependency group or extra runtime requirements. The default suite is offline. [Evaluator tests](../../../tests/evaluator/test_evaluator.py) cover role selection, private provider sessions, and cleanup on success and failure. [Tau2 evaluator tests](../../../benchmark/integrations/tau2/tests/test_evaluator.py) cover trials, graph loading, native tools, judge preflight, and ordered persistence using scripted models.

Live experiments use the CLI or Python API above, with model entries from `config/agents.toml` selected through `models`. Select domains through `Tau2EvaluatorConfig.domains`. Inspect the saved summary for all requested outcomes, including failures; agent success on every task is not required. Report scripted reference tests and live agent outcomes separately.

[evaluator.py](../../../benchmark/integrations/tau2/evaluator.py) records `SOURCE_REVISION` for provenance. Test case IDs belong in the tests; experiment selections come from the caller.

The [retail](../../../benchmark/graph/tau2/retail/package/graph.json) and [telecom](../../../benchmark/graph/tau2/telecom/package/graph.json) packages are the authoritative domain packages. Retail `handle_retail_requests.control.on_missing_input` is `fail`: unresolved required input or an agent-reported `missing_input` ends the run as failed. Telecom uses the controls and overlay in its package. Experiments load these packages directly and record their paths as `graph_package`.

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

The integration initializes separate agent/customer databases. Assertion helpers are checked for read-only behavior and observe live state directly. Scoring reads final state; synchronization runs after executed/setup calls and reference actions. Database equality uses the source's sorted-key/default-string representation directly, without a digest or UUID normalization.

## Limitations

Retail cases 2–4 contain a reference lookup for a missing product; reference execution records the action index/error type and continues with later actions. Independently generated bill IDs retain the source comparison behavior and are not normalized for equality.

Tool-call initialization history, audio variants, and domains beyond retail/telecom are unsupported. Text-only initial history is supported. Simulator seeds are not synthesized; unsupported seed settings are recorded as null. Caller model availability and failures remain visible in outcomes. AWS uses the same interfaces and has offline model-message coverage; live AWS acceptance is unverified.
