# Evaluator implementation documentation

The evaluator runs a system under test against benchmark-owned cases, keeps execution reports separate from scores, and writes a shared result format. This documentation describes the general-purpose implementation in [src/evaluator](../../src/evaluator), including its DeepAgent baseline. Benchmark details belong in their own documentation. Implementation plans remain under `plans/evaluator`.

| Document | Contents |
| --- | --- |
| [Architecture](architecture.md) | Responsibilities, execution lifecycle, conversation loop, failures, and persistence. |
| [Data model](data-model.md) | Request, report, score, tool, and saved-result fields and relationships. |
| [Module reference](module-reference.md) | Evaluator contracts, lifecycle hooks, execution, and persistence functions. |
| [Instructions](instructions.md) | User-owned benchmark registry, evaluator CLI, model roles, workers, retries, and progress. |

## Using an agent

The caller supplies `benchmark`, an open provider session, and, for AgentFlow, a policy graph package. Harness profile keys are derived from each resolved model.

```python
from evaluator import AgentFlow, BaselineDeepAgent

async with AgentFlow(policy_graph_package, provider_session=session) as agent:
    graph_run = await benchmark.evaluate(agent)

baseline = BaselineDeepAgent(provider_session=session, system_prompt=policy_text, max_steps=200)
baseline_run = await benchmark.evaluate(baseline)
```

Each integration supplies a stable `task_id` and implements `prepare_case(case)` without execution plumbing. Optional `native_ids(case)` returns additional JSON identifiers that the loop captures before preparation and preserves on every outcome. Prepared cases expose `text`, `documents`, and `tools`; the loop owns the case before calling optional `open()`, then constructs `AgentRequest`. Optional `finalize_result(case, prepared, result)` attaches benchmark diagnostics once before cleanup. Both lifecycle hooks default to no-ops. Evaluation itself creates no files. Configure AgentFlow's `workspace_store_root` to place its artifacts inside a saved run; see [run persistence](#saving-results).

AgentFlow, baseline, and routing borrow their provider session. `AgentFlow.aclose()` and async context exit do not close it. The session closes its own models/clients after all execution and scoring consumers finish.

`prepare_case()` returns an unopened case; the shared loop calls `open()` once. Direct users of `prepare_case()` own opening and cleanup themselves.

## Public conversation input

Conversational cases override `PreparedCase.conversation()` to return their current delivered dialogue as `ConversationMessage(role="user" | "assistant", content=...)` values. Include initial conversation and later exchanges from the case's existing transcript. Keep brief task instructions in `text` and attachments in `documents`. Policy rules belong in AgentFlow's graph/node prompts or the baseline's configured system prompt. Private simulator prompts, grading inputs, and simulator-only tools stay outside the public dialogue. No conversation JSON attachment is required.

The shared loop supplies this read-only source on `AgentRequest`. `request.messages(mode)` validates the current dialogue and returns ordinary role/content messages, preceded by static request text. Its default `full` selection includes all delivered dialogue; custom agents can request `latest` to select the newest user message. Selection does not change the complete scoring transcript.

`BaselineDeepAgent` always starts with the complete initial dialogue and retains subsequent messages and tool results in one continuous DeepAgent loop. It has no conversation-mode option. The callback is execution-only and excluded from request serialization; selected messages remain in the agent's ordinary history.

AgentFlow supplies brief task text followed by current public dialogue before the coordinator's node-start instruction. An evaluator-owned `NodeExecutor` subclass overrides only `run_attempt(messages=...)` and delegates execution to the original implementation. `ExecutionCoordinator` and `HookExecutor` use their existing constructors; no executor callback, source change, new tool, or document is required. Set `AgentFlow(..., conversation_mode="full")` (default) for all public dialogue, or `"latest"` for the most recent user message. Selection is refreshed on every node attempt, including retries. Model/tool exchanges inside an attempt remain intact; later nodes receive public dialogue again and use workspace memory/history for earlier domain-tool evidence.

`AgentRequest.text` is copied into `RunRequest.text` for the workspace record; that storage path does not itself feed the model. If both text and attachments are empty, the bridge records the initial public dialogue as executor request text to satisfy its existing input validation. Model messages still come from the original request, so that record is not injected twice. Both completely empty input and invalid dialogue fail through the existing failure handling.

The shared `EvaluatorConfig.conversation_mode` setting selects AgentFlow context and records the choice. The baseline keeps its continuous conversation. Supply baseline policy through each `EvaluationGroup.baseline_prompt`; the runner saves the resolved prompt only for baseline jobs.

## Optional tool execution and model conversations

A prepared case can own a `ToolSession` to execute and record tools for one or more roles. Supply already-bound `EvaluatorTool` values; the session checks role availability, validates arguments, serializes execution under one lock, and retains a single transcript. Use `wrap_tool(role, name)` for an agent callable with generated IDs, or `process_turn(message)` when the caller already supplies tool-call IDs. A benchmark that records through its native runtime can continue doing so.

`ModelConversation` maintains a session-resolved model's messages and bounded tool-response loop. It delegates execution and recording to the same session. Callers supply the full prompt and map model/input roles to transcript roles. For example, with caller-owned `agent_tools`, `customer_tools`, an open `provider_session`, and `customer_prompt`:

```python
from evaluator import ModelConversation, ToolSession
from provider import ModelSelection

session = ToolSession({"agent": agent_tools, "customer": customer_tools})
exposed = [session.wrap_tool("agent", tool.name) for tool in agent_tools]
conversation = ModelConversation(
    customer_prompt, process_turn=session.process_turn,
    provider_session=provider_session, model_selection=ModelSelection("customer-model", "low_thinking"), scope="customer",
    tools=customer_tools, speaker="customer", partner="agent", max_tool_turns=20,
)
reply = conversation.respond_to("Please describe the issue.")
# The prepared case uses session.trajectory when scoring and closes the session in close().
```

Tool functions raise LangChain `ToolException` for expected business failures; the session records those and invalid arguments as recoverable error results. Other execution/serialization failures retain a sanitized result, set `execution_error` to the exception type, and propagate. The benchmark decides how that failure affects scoring. Domain synchronization belongs inside the supplied callable, including a `finally` block when mutation can precede an error. An optional `before_turn` callback can reject calls after benchmark-specific termination; it runs under the session's reentrant `lock`.

Override `ModelConversation.is_stop(text)` to recognize native stop rules. Stop text suppresses accompanying tool calls; the benchmark decides whether to prohibit future interaction. Tool-turn exhaustion returns `None` and sets `limit_reached`, without recording synthetic speech. The session and conversation do not own model clients, domain databases, reward logic, or persistence. Existing `Benchmark`, `PreparedCase`, and shared-loop contracts remain unchanged. See the [module reference](module-reference.md#interactionpy) for the optional records and methods.

`provider_session`, a `model_selection`, and a unique conversation `scope` are required. The conversation resolves the model and binds tools once, and exposes `agent_record` and aggregate `current_usage`. Keep the provider session open through the conversation and final scoring.

## Model setup and graph loading

`provider.ModelProvider` handles model setup and client cleanup. The `Evaluator`
owns role mapping: `agent` uses the `agent` default, `hook` the `hook` default, and every other declared role the `others` default from `[role_defaults]`.
A role uses its default unless `EvaluatorConfig.models` supplies a model and alias. Provider and inference parameters come only from `config/agents.toml`.
The evaluator's old `ModelProvider` export and `providers.py` module are removed.
Direct Python callers use the centralized provider:

```python
from pathlib import Path
from evaluator import AgentFlow, PolicyGraph
from provider import ModelProvider, ModelSelection

provider = ModelProvider(default_overrides={"agent": ModelSelection("global.anthropic.claude-sonnet-5", "low_thinking")})
graph = PolicyGraph.load(Path("path/to/policy/package"))
with provider.open() as session:
    agent = AgentFlow(graph, provider_session=session)
    # Pass `session` and `ModelSelection` values to your benchmark; it resolves its own models.
```

`Evaluator` defaults to the `agent` role; subclasses declare additional
`model_roles`. `validate()` checks selections without creating clients and saves
role provenance in its settings. `run()` first builds every selected role model once, so a model that cannot be built stops the run before any job starts. Each task attempt then opens its own provider session and passes it, with `model_selections`, to the benchmark factory, which resolves the models it needs in separate scopes. Sessions remain open through benchmark scoring.

Finish all model consumers inside the session. Session exit owns cleanup;
AgentFlow borrows supplied models and sessions and does not close them.

`PolicyGraph` is the executor graph class reexported by the evaluator. `PolicyGraph.load(path)` loads and validates a package from its source path. AgentFlow accepts either that object or a package path directly.

## Saving results

`save_run_results(run, output_dir, provenance)` writes per-case records and returns a list of summary records. Provenance is a caller-supplied JSON-serializable mapping included in each case record; no separate manifest or whole-run file is written.

```python
from pathlib import Path
from evaluator import save_run_results

run = await benchmark.evaluate(agent)
summary = save_run_results(run, Path("runtime/example"), provenance={"benchmark": "example", "model": model_id})
```

Source indices are optional. A nonnegative integer `native_ids["index"]` selects a `task_<index>` directory, with `native_ids["trial"]` defaulting to zero. If any indexed trial is nonzero, indexed records use trial directories. Records without an index use `execution_<escaped execution_id>/result.json`; no synthetic index is assigned. Other native identifiers are preserved unchanged.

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
async with AgentFlow(policy_graph_package, provider_session=session, workspace_store_root=output / "cases") as agent:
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

The shared loop preserves identifiers supplied by `native_ids(case)` on failures as well as successes; runners do not repair results before saving. For multiple agents or domains, pass separate group directories to the writer and use `save_summary` for their combined list.

`create_eval_run_dir(policy_id, *, results_root=DEFAULT_RESULTS_ROOT, eval_run_id=None)` validates directory names, reserves `benchmark/results/<policy_id>/eval_YYYYMMDD_HHMMSS_NNNN/`, and creates an empty `cases/` subtree. The timestamp is UTC; a local integer starts at one and increments when exclusive directory creation encounters a collision. Explicit IDs are used exactly and fail if occupied. This function arranges workspace storage independently of serialization. The default results root is relative to the caller's working directory.

AgentFlow passes its `workspace_store_root` (here `cases/`) directly to the executor, which creates its normal `<policy_id>/<executor_id>/` subtree there. Reports preserve the evaluator-assigned attempt ID and reference the executor's files through artifact paths. The executor's default layout, timestamp naming, and history format remain unchanged. Task IDs never appear in workspace paths, and runs sharing a store must start in different seconds. The shared evaluator gives each attempt its own `workspace/` store.

Evaluation itself creates no result files. Baselines and preparation failures need no attempt directory. A baseline can be evaluated without reserving a directory and saved afterward. The writer accepts an existing output directory containing workspaces, but rejects an existing case record directory. It never moves or copies workspaces. An empty run writes an empty summary list.

Writes are synchronous and not transactional. A filesystem, serialization, or artifact-read failure can leave partial output; errors propagate to the caller. Artifact references are local paths, so the output is not a self-contained portable bundle.

See the [data model](data-model.md) for field definitions.

## Verification

Run from the repository root:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/evaluator benchmark/integrations/tau2/tests/test_provider.py benchmark/integrations/tau2/tests/test_dataset.py -q
```

These are offline checks. Benchmark-specific capabilities and live acceptance instructions are documented separately; see the [tau2 integration](../benchmarks/tau2/README.md).

Related documentation: [Executor](../executor/README.md), [AI providers](../ai-provider/README.md), [Project documentation](../README.md).
