# Developing a benchmark integration

This guide is for a developer adding a dataset to the evaluator bridge and comparing AgentFlow with `BaselineDeepAgent`. Run commands from the repository root. Paths below are relative to that root unless they are documentation links.

The integration supplies cases, visible inputs, executable tools when needed, and native scoring. The bridge already supplies agent execution, case lifecycle, execution IDs, model ownership, workers, retries, progress, and persistence. Start by checking whether an existing integration can load the new dataset through configuration; a new split or data file does not necessarily need a new integration.

## 1. Establish the benchmark contract

Inspect the dataset and its native tools/evaluator before writing an adapter. Record these decisions in `docs/benchmarks/<name>/README.md`:

| Question | Required decision |
|---|---|
| What is one case? | Native ID, source location, split, and trial semantics |
| What can the agent see? | Task request, documents, public dialogue, policy, and permitted tools |
| What remains private? | Expected answers, grading assertions, reference actions/state, and private simulator instructions |
| What executes tools? | Existing native functions, their arguments/results, state owner, and expected business errors |
| Does the dataset need interaction? | Simulator role, allowed simulator tools, opening conversation, stop conditions, and limits |
| What is scored? | Native evaluator entry point, required inputs, component meanings, total score scale, and termination rules |
| What constitutes an evaluation failure? | Missing inputs, unavailable judge, invalid judge output, or implementation failures that prevent a valid score |
| What must be reproducible? | Dataset/source revision, selection, policy/graph version, model settings, limits, and supported seeds |

Reuse the dataset's native schemas, tool implementations, and scoring where practical. Do not rename or duplicate all of them to resemble Tau2. Adapt only the boundary needed by this bridge. Inspect imports before reuse so loading tools does not also start a native runner, construct model clients, or load unrelated runtime packages. Preserve required license notices and document material changes to native semantics.

A stateful dataset needs isolated state for each case and attempt. Use its actual final state for scoring. Build a separate reference state only if its native metric requires one. Do not add checkpointing, restoration, or trajectory replay unless the dataset actually requires them for its evaluation contract.

## 2. Create only the files the integration needs

| Location | Developer responsibility |
|---|---|
| `benchmark/dataset/<source>/` | Native data and any deliberately reused source; document how a clean checkout obtains required files |
| `benchmark/integrations/<name>/__init__.py` | Export the benchmark's public entry point |
| `benchmark/integrations/<name>/provider.py` | Implement `Benchmark` and `PreparedCase`; initially keep small loading/scoring helpers here |
| `benchmark/integrations/<name>/evaluator.py` | Registered `Evaluator` subclass supplying task selection, fresh benchmark constructors, baseline policy, and necessary preflight checks |
| `benchmark/integrations/<name>/tests/` | Focused offline tests of this dataset's integration |
| `benchmark/graph/<name>/<group>/package/` | Validated AgentFlow policy graph package for each policy group |
| `benchmark/configs/<name>.toml` | Reusable batch settings once the integration is connected to CLI dispatch |
| `docs/benchmarks/<name>/README.md` | Setup, supported data, runnable commands, metric definitions, and limitations |

Separate loading, tools, or scoring into additional modules only when their size or responsibilities justify it. A dataset without tools needs no tool registry or simulator. A dataset with native typed records needs no second set of equivalent models. Required files must be tracked or have explicit acquisition instructions; a locally present ignored database is insufficient for reproduction.

Keep dataset imports, prompts, reward rules, and documentation out of `src/evaluator` and `docs/evaluator`. Use the existing executor through AgentFlow. Adding a dataset should not require changing executor code.

## 3. Implement the four required methods

Import the public contracts from `evaluator`. Their source is [contracts.py](../../src/evaluator/contracts.py), with the full [API reference](../evaluator/module-reference.md) available separately.

| Method | What to write |
|---|---|
| `Benchmark.cases()` | Return native cases in the selected order. Represent independent trials explicitly if the dataset supports them. |
| `Benchmark.task_id(case)` | Return the stable source task ID. Multiple trials of the same task share this ID. |
| `Benchmark.prepare_case(case)` | Return a fresh `PreparedCase` with isolated state and bound tools. |
| `PreparedCase.evaluate(report)` | Calculate native scores and return `BenchmarkResult(execution_id=report.execution_id, ...)`. |

Optional hooks address specific needs:

| Hook | Use it when |
|---|---|
| `Benchmark.native_ids(case)` | Persist native task ID, original source index, trial, domain, or other JSON identifiers, including on preparation failure. Do not renumber source indices after filtering. |
| `PreparedCase.open()` | Initialization acquires resources or can fail after constructing the case. The shared loop then owns cleanup even if opening fails. |
| `PreparedCase.conversation()` | Return the current public dialogue as `ConversationMessage` values, without side effects. |
| `PreparedCase.close()` | Release case-owned resources after success or failure. Do not close caller-supplied model clients. |
| `Benchmark.finalize_result(case, prepared, result)` | Attach dataset diagnostics once on success or failure before cleanup. `prepared` can be `None`; retain captured identity and failure information. |

The shared lifecycle is: capture identity → prepare case → open → construct request → run agent → score → finalize result → close. The loop assigns `execution_id`, correlates records, and handles ordinary failures. If the agent report has status `failed`, prepared scoring is skipped. Do not replace `Benchmark.evaluate()` with another execution loop or use finalization to rerun scoring.

### Minimal example

This teaching example evaluates exact final text. Its JSON records have `id`, `request`, and private `expected` fields. Use your native task schema and metric in a real integration; this format is not required by the bridge. The example can live in `benchmark/integrations/my_benchmark/provider.py`:

```python
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from evaluator import AgentReport, Benchmark, BenchmarkResult, PreparedCase


class TaskRecord(BaseModel):
    """One input record for the example exact-text dataset."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    id: str
    request: str
    expected: str


class TextCase(PreparedCase):
    """Expose the request while retaining the expected answer for scoring."""

    def __init__(self, task: TaskRecord) -> None:
        self.task = task
        super().__init__([], text=task.request)

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        """Compare the final answer with the dataset's expected text."""
        answer = report.read_scoring_response().strip()
        score = float(report.status == "completed" and answer == self.task.expected)
        return BenchmarkResult(
            execution_id=report.execution_id,
            score=score,
            score_components={"exact_match": score},
        )


class TextBenchmark(Benchmark):
    """Run selected exact-text records through the shared evaluator."""

    def __init__(self, tasks: Sequence[TaskRecord]) -> None:
        self.tasks = tuple(tasks)

    def cases(self) -> Sequence[TaskRecord]:
        """Return tasks in selection order."""
        return self.tasks

    def task_id(self, case: TaskRecord) -> str:
        """Return the source task ID."""
        return case.id

    def native_ids(self, case: TaskRecord) -> dict[str, str]:
        """Preserve source identity in saved results, including failures."""
        return {"task_id": case.id}

    def prepare_case(self, case: TaskRecord) -> TextCase:
        """Create a fresh executable case."""
        return TextCase(case)
```

`report.read_scoring_response()` uses nonempty `report.output`, otherwise the last completed node's result summary from declared history. This text-scoring example requires an AgentFlow graph whose final completed summary contains the answer. No declared history or no completed result yields empty text; declared artifact read/parse errors propagate through the scoring failure path. For graphs with structured answers, use `report.read_structure_output()` instead, then validate and extract the benchmark's domain field. That method returns the last completed node's structured object or `None` when absent, without falling back to earlier nodes, text, or memory. SOP-Bench uses `final_decision_xml` from this object and explicit `report.output` for baselines. `read_output()` retains its separate memory fallback. For customer-communication metrics, score delivered dialogue; neither a summary nor a structured result establishes delivery.

Use `attempts = report.read_tool_calls()` when native scoring needs recorded tool attempts, including rejected arguments and unavailable tool names. The report owns inline message and AgentFlow audit parsing. It preserves order, repeated calls, and malformed argument text; missing history or declared artifact failures propagate. These records establish attempts only. Use case-owned native trajectories and backend state for successful operations and business outcomes. Both readers leave the report and its persisted representation unchanged.

## 4. Supply visible inputs and executable tools

Pass the brief task request through `PreparedCase.text` and task attachments through `RequestDocumentSpec(name=..., media_type=..., content=...)`. Supply policy to AgentFlow through its graph package and to the baseline through its system prompt. Never place expected answers or evaluator instructions in the request to simplify scoring.

For tools, bind native functions to this case's state and expose `EvaluatorTool(name, description, func, args_schema=...)`. `args_schema` is an optional Pydantic model class; the bridge can infer schemas from a function's real signature. Preserve names, descriptions, defaults, and argument types. A generic `**kwargs` wrapper needs an explicit schema. A schema dictionary alone is not the current `args_schema` API.

Prefer the dataset's existing registration/discovery mechanism. Expose the proper surface for each role; reference actions are grading inputs, not a tool allowlist. Execute real native functions so their mutations and errors affect the state being scored.

When the native implementation does not already own execution recording, use shared `ToolSession`. It serializes calls within a case, validates arguments, records results, and retains one trajectory. This excerpt assumes `native_agent_tools` contains already-bound `EvaluatorTool` values:

```python
from evaluator import ToolSession

session = ToolSession({"agent": native_agent_tools})
exposed_tools = [session.wrap_tool("agent", tool.name) for tool in native_agent_tools]
```

Store the session on the prepared case, pass `exposed_tools` to its base constructor, use `session.trajectory` for scoring where needed, and call `session.close()` during case cleanup. Do not execute or record the same call again in a simulator wrapper. Expected business failures should become `langchain_core.tools.ToolException`; unexpected implementation failures must remain failures. Domain synchronization belongs in the native callable or the smallest necessary integration wrapper, not in the shared evaluator.

For a simulated customer or another model-controlled role, reuse `ModelConversation` when appropriate. It accepts a caller-supplied model and prompt, binds permitted tools, and sends turns through the same session. The dataset still owns scenario instructions, role visibility, stop markers, and limits. See the [working conversation example](../evaluator/README.md#optional-tool-execution-and-model-conversations); do not add a simulator to a dataset that has no interactive role.

Keep `conversation()` limited to public user/assistant text. AgentFlow reads it at each node attempt using `full` or `latest` selection. Baseline always starts with the full initial dialogue and retains later exchanges in its continuous agent loop; there is no baseline conversation-mode setting.

## 5. Preserve the native scoring contract

Calculate the native metric from the required final state, tool records, delivered messages, or extracted answer. Return its total as `BenchmarkResult.score` and named components as JSON-compatible `score_components`. Preserve native aggregation and document the scale. Do not silently replace the native metric with a convenient success flag.

Distinguish three outcomes:

| Outcome | Representation |
|---|---|
| Execution completed and native criteria passed | Valid score and components |
| Execution completed and native criteria failed | Valid lower or zero score; an ordinary benchmark failure is not an evaluator exception |
| Execution/scoring could not finish | Shared failure record, diagnostic phase/type, and an explicit indication that the native score is incomplete |

Raise actual preparation/scoring exceptions through the shared failure path. If the native metric has multiple components, use `finalize_result()` only when needed to retain already-calculated components, completeness, or trajectory on failure. Do not label a placeholder zero or an available subset of components as a complete native reward.

Define which transcript fields may be saved. Preserve useful call IDs, names, arguments, outputs, roles, and errors as permitted by the benchmark, while excluding credentials, private simulator prompts, and reference answers/state. The shared writer does not know which native fields are private; that filtering belongs to the integration.

Keep native IDs in `native_ids()`. Keep provenance such as selected split, exact IDs, source version, graph/policy version, limits, and seed support in the per-group metadata passed to the experiment runner. Use null or a stated limitation for unsupported seeds rather than claiming reproducibility the provider cannot supply.

## 6. Register an Evaluator subclass

Create `benchmark/integrations/my_benchmark/evaluator.py` with a subclass of the shared [Evaluator](../../src/evaluator/evaluator.py). Its `prepare()` method loads native data and returns `EvaluationGroup` values. The base validates common settings, loads graphs, creates agents/models, schedules workers, retries failures, and saves results. No native module modifies the CLI parser.

The following continues the exact-text example. It assumes `tasks.json`, `policy.md`, and a graph package at `graph_root/default/package`. These are example inputs, not files supplied by this guide:

```python
from collections.abc import Mapping
from functools import partial
from pathlib import Path

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import TypeAdapter

from evaluator import EvaluationGroup, Evaluator, EvaluatorConfig
from benchmark.integrations.my_benchmark.provider import TaskRecord, TextBenchmark


class TextEvaluatorConfig(EvaluatorConfig):
    """Require this dataset's source path and accept shared execution settings."""

    dataset_root: Path


def make_benchmark(task: TaskRecord, models: Mapping[str, BaseChatModel]) -> TextBenchmark:
    """Construct fresh native state; this benchmark needs no secondary model."""
    return TextBenchmark((task,))


class TextEvaluator(Evaluator):
    """Prepare native text tasks and inherit shared experiment execution."""

    config_type = TextEvaluatorConfig
    metrics = ("exact_match",)

    def prepare(self) -> dict[str, EvaluationGroup]:
        data = self.config.dataset_root
        tasks = TypeAdapter(list[TaskRecord]).validate_json((data / "tasks.json").read_text(encoding="utf-8"))
        by_id = {task.id: task for task in tasks}
        if not tasks or len(by_id) != len(tasks):
            raise ValueError("Tasks must have unique source IDs.")
        if self.config.task_indices is not None:
            tasks = [tasks[index] for index in self.config.task_indices]
        elif self.config.task_ids is not None:
            tasks = [by_id[task_id] for task_id in self.config.task_ids]
        if self.config.num_trials != 1:
            raise ValueError("This example implements one trial per task.")
        return {"default": EvaluationGroup(
            task_ids=tuple(task.id for task in tasks),
            factories=[partial(make_benchmark, task) for task in tasks],
            baseline_prompt=(data / "policy.md").read_text(encoding="utf-8"),
            provenance={"dataset_path": str(data)},
        )}
```

The base `model_roles` defaults to `("agent",)`. Interactive benchmarks declare additional roles on the subclass and consume the supplied models in their constructors. Concrete provider construction and client cleanup stay in the base. Add native config fields/validators or narrow permitted shared values in the config subclass. Source/graph paths, selection fields, workers, and common limits are already defined centrally.

`prepare()` must not call models or write artifacts. Override `preflight()` only for an actual native probe, such as Tau2's NL judge check; it runs once after validation and output initialization. Native scoring stays in `PreparedCase.evaluate()`. Each construction function creates fresh state for each architecture/attempt, with one task per function and optional serial trials when retries are disabled.

Add the class to the user-owned registry:

```toml
[my_benchmark]
evaluator = "benchmark.integrations.my_benchmark.evaluator:TextEvaluator"
```

Then create an experiment TOML with `benchmark = "my_benchmark"`, dataset/graph paths, agents, and model IDs in `[models]`. For a real dataset, include actual source/data/policy revisions and split in group provenance. Do not invent version values.

See [Tau2Evaluator](../../benchmark/integrations/tau2/evaluator.py), [SOPBenchEvaluator](../../benchmark/integrations/sop_bench/evaluator.py), and the [shared settings and lifecycle](../evaluator/instructions.md). New registrations need no evaluator source edits, parser callbacks, worker pools, or result writers.

## 7. Run AgentFlow versus baseline

Prepare a graph package from the same reviewed policy/SOP supplied to the baseline. Validate it with `PolicyGraph.load()` before live model calls. The package includes `graph.json`, `memory.md`, and any required overlay/resources/skills. Keep expected task answers and grading inputs out of both the graph and baseline prompt.

| Setting | AgentFlow | BaselineDeepAgent |
|---|---|---|
| Policy | Loaded graph package for the group | Policy text in `baseline_prompt` |
| Task and domain tools | Same prepared-case contract | Same prepared-case contract |
| Agent model | Configured `agent` role | Same configured `agent` role for a controlled comparison |
| Public dialogue | Refreshed per node attempt; `full` or `latest` | Full initial dialogue and one continuous loop |
| Budget | Existing graph/executor limits | Runner's `max_steps` |
| Output | Usually workspace, memory, and history artifacts | Final output and inline history |

`max_steps=80` does not set an 80-step AgentFlow budget. Record both architectures' actual limits and explain their differences. Also document the baseline implementation used, including its normal DeepAgent capabilities; do not describe it as a custom bare model loop.

The following is a working CLI pattern using the existing Tau2 configuration. The first command validates selection; the second runs both architectures, five workers total, without retries, reporting every two minutes:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau2.toml --set "agents=['agentflow','baseline']" --set max_retries=0 --dry-run
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau2.toml --set "agents=['agentflow','baseline']" --set workers=5 --set max_retries=0 --progress-interval 120
```

Use the registered subclass's config path in these commands. Shared settings and native subclass fields use TOML configuration and the same --set override syntax. The settings model validates supported fields and values.

The existing [Tau2 configuration](../../benchmark/configs/tau2.toml) selects both retail and telecom test splits. The [SOP-Bench configuration](../../benchmark/configs/sop_bench.toml) selects one development case and requires only an agent model. To select particular Tau2 cases:

```powershell
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau2.toml --set "domains=['telecom']" --set "task_indices=[267]" --set max_retries=0
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/tau2.toml --set "domains=['retail']" --set "task_ids=['39','49','60']" --set max_retries=0
```

Tau2 task IDs and source indices require one domain and must belong to the selected split. SOP-Bench IDs and indices identify original CSV rows. Omitted selection means all SOP-Bench rows or all tasks in the selected Tau2 domains/split. Changing the CLI task selector clears the other selector from the config file.

Start with one development case, one worker, and retries disabled for each architecture. Check actual calls and native scores before selecting the full split. Use a new output directory for each experiment. Enable `--set max_retries=2` only when you want up to two extra attempts after execution/scoring failures. A valid completed zero score is not retried automatically.

Monitor another terminal with the actual output path printed by the runner:

```powershell
.\.venv\Scripts\python.exe -m evaluator.cli --status PATH_TO_RUN
```

See the [evaluator instructions](../evaluator/instructions.md) for detailed flags, provider switching, status, and failure handling.

## 8. Verify and interpret the saved results

The shared runner writes `summary.json` for terminal outcomes, `first_attempt_summary.json` for original attempts, and `progress.json` for all scheduled jobs and attempts. Each architecture/group has separate `job_N/attempt_N` records. The base class also records resolved `run_settings.json`. Construction failures may have a `failure.json` instead of a normal case record, so inspect progress as well as summary row counts.

Verify the first live runs against these questions:

- Do saved native IDs match the selected cases and trials for both architectures?
- Are model settings, policy/graph sources, limits, and source/data provenance recorded?
- Do tool arguments, results, errors, and final state demonstrate that real native functions executed?
- Can each component and total be explained using the native scoring rules?
- Are missing or failed evaluations visible separately from valid zero rewards?
- Can saved records locate the trajectory and agent artifacts needed to diagnose a failed task?

For a comparison, hold the task selection, policy source, native tool semantics, agent model/settings, and simulator/judge configuration constant. Construct fresh state for each architecture. Report execution/scoring completion separately from task success and mean native score. Do not silently exclude failed evaluations from denominators.

Progress averages use numeric component values already stored in results. A mean of per-case tool accuracies is not necessarily accuracy over all tool calls. Define the intended aggregation in the dataset documentation. The progress formatter displays percentages, so select normalized components for that display and explain any non-normalized native score scale.

Use first-attempt results for an unassisted first-attempt comparison. Terminal summaries with recovery retries answer a different question. Independent trials require independent planned executions; retries are not independent trials or a Pass-k estimate. Development fixtures establish integration behavior, not held-out performance.

## 9. Completion checklist

Add focused offline tests for the new integration's behavior, using existing shared contracts and scripted models/agents where needed:

- Loading validates the selected native records and preserves source identity/order.
- Visible inputs and tools exclude private grading inputs and simulator-only information.
- Representative native tool reads, mutations, and business errors work through the exposed surface, if the dataset has tools.
- A known successful case and a deliberately unsuccessful case receive the correct native components and total; do not establish correctness solely by comparing two paths that share the same bug.
- Stateful cases and fresh attempts are isolated, and case-owned resources close after relevant failures.
- Scoring failures retain identity and are distinguishable from valid zero scores in saved results.

Run only tests that exist. For example, after creating the integration's tests directory:

```powershell
.\.venv\Scripts\python.exe -m pytest benchmark/integrations/my_benchmark/tests -q --show-capture=no
```

Do not duplicate tests of shared worker pools, providers, or serialization merely because the integration uses them. Keep ordinary tests offline; make live model runs explicit experiments.

The integration is ready when its setup is reproducible, the native adapter and meaningful offline checks work, the documented CLI validates and runs its config, and at least one end-to-end case from each architecture has inspectable tools/artifacts and a valid native score or an accurately reported failure. Deliver the implementation, configuration, graph/policy inputs, dataset documentation, and saved verification evidence together. A benchmark is not required to give every agent a passing score.
