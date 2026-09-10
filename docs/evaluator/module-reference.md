# Evaluator module reference

This reference covers the classes and functions currently implemented in `src/evaluator`, followed by the current tau2 integration. Field-level contracts and saved JSON are described in the [data model](data-model.md); lifecycle and ownership are described in the [architecture](architecture.md).

## Public package exports

[src/evaluator/__init__.py](../../src/evaluator/__init__.py) exports `Agent`, `AgentFlow`, `BaselineDeepAgent`, `AgentRequest`, `RequestDocumentSpec`, `AgentReport`, `Benchmark`, `PreparedCase`, `BenchmarkResult`, `BenchmarkRun`, `EvaluatorTool`, `Tool`, `build_base_tool`, `build_base_tools`, `evaluate`, `save_run_results`, and `save_summary`. Benchmark integrations are not imported by this package. Top-level imports do load the AgentFlow executor dependencies.

## contracts.py

Source: [contracts.py](../../src/evaluator/contracts.py).

| Class or member | Inputs and output | Responsibility and behavior |
| --- | --- | --- |
| `RequestDocumentSpec` | Required name, media type, bytes | Frozen boundary model for one visible attachment. |
| `AgentRequest` | Required task ID and execution ID; optional text/documents | Visible inputs for one case. |
| `AgentReport` | Required execution ID/status; optional output/history/artifacts/diagnostics | Agent-owned outcome, independent of benchmark scoring. |
| `AgentReport.read_output()` | No arguments → `str` | Prefer inline output, otherwise read the memory artifact; return empty on missing reference or an `OSError`. |
| `BenchmarkResult` | Required execution ID/score; optional native IDs/components/reason/diagnostics | Benchmark-owned outcome. |
| `BenchmarkRun` | Report/result tuples → aggregate model | Keeps the two record sequences separate and in caller-provided order. |
| `Agent` | Abstract base | Contract implemented by both execution architectures. |
| `Agent.name` | Property → `str` | Defaults to the concrete class name; subclasses can override it for provenance. The writer does not insert it automatically. |
| `Agent.run(request, tools)` | Async abstract method → `AgentReport` | Execute a single prepared case; tools are supplied separately from the request. |
| `PreparedCase.__init__(tools, *, text="", documents=())` | Tool sequence and visible inputs | Stores inputs without an execution ID or workspace; subclasses own any additional native state. |
| `PreparedCase.evaluate(report)` | Abstract method → `BenchmarkResult` | Score the agent using case-owned native state and criteria. |
| `PreparedCase.close()` | No arguments → `None` | Default no-op; override to release case resources. Called after execution/scoring even on failure. |
| `Benchmark.task_id(case)` | Native case → nonblank `str` | Required stable source identity, shared across repeated trials. |
| `Benchmark.cases()` | Abstract method → `Iterable[Any]` | Enumerate executions in a stable integration-defined order. |
| `Benchmark.prepare_case(case)` | Native case → `PreparedCase` | Abstract method for allocating isolated visible inputs and native state. |
| `Benchmark.evaluate(agent)` | Async method → `BenchmarkRun` | Delegates to the shared loop through a local import to avoid a module cycle. |
| `Tool` | Alias | Refers to `EvaluatorTool` from `tools.py`; it is not a second wrapper type. |

## tools.py

Source: [tools.py](../../src/evaluator/tools.py).

| Class or function | Inputs and output | Behavior |
| --- | --- | --- |
| `EvaluatorTool` | Name, description, callable, optional Pydantic argument schema | Frozen dataclass holding the actual case callable. |
| `EvaluatorTool.__post_init__()` | Dataclass fields → validation | Reject blank names and non-callable implementations. |
| `build_base_tool(tool)` | `EvaluatorTool` → LangChain `BaseTool` | Creates `StructuredTool.from_function` using the supplied name, description, function, and schema. Without a schema, LangChain infers it. |
| `build_base_tools(tools)` | Iterable of evaluator tools → list of `BaseTool` | Converts in order and raises `ValueError` on duplicate case-tool names. |

The conversion is shared evaluator infrastructure. It does not import the executor or instantiate a benchmark environment. Runtime tool exceptions follow the consuming agent framework's handling; the wrapper does not add its own retry policy.

## evaluate.py

Source: [evaluate.py](../../src/evaluator/evaluate.py).

### evaluate(benchmark, agent)

Returns `BenchmarkRun` asynchronously after visiting each native case serially. It obtains and validates `benchmark.task_id(case)`, assigns an execution ID in memory, calls `prepare_case(case)`, constructs a validated `AgentRequest`, and executes the agent. It scores reports other than exact `status="failed"` and closes every successfully prepared case in `finally`. It records preparation, input validation, execution, scoring, and cleanup failures and continues to subsequent cases. Invalid source task identities propagate; the loop does not invent a task ID. Report and score ID mismatches become phase-specific failures. Every result retains the task ID in `native_ids`. The loop creates no files or directories.

An agent-returned failed report is preserved, including its history/artifacts. The loop produces a zero-score `agent_error` result with report diagnostics and skips case scoring. A raised agent exception instead creates a new failed report with diagnostics but no partial history. No model client is created or closed by the shared loop.

| Internal function | Inputs and output | Purpose |
| --- | --- | --- |
| `_failure_result(execution_id, phase, error)` | Identity, phase, exception → `BenchmarkResult` | Zero score, `<phase>_error`, and exception type/message diagnostics. |
| `_failure_report(execution_id, phase, error)` | Identity, phase, exception → `AgentReport` | Failed execution report with the same phase/error details. |
| `_record_cleanup_failure(results, execution_id, error)` | Mutable result list, identity, exception → `None` | Adds `cleanup_error` to the matching last result; if none matches, appends a cleanup failure result. |

These helpers are implementation details. Integrations should use `Benchmark.evaluate` or the exported `evaluate` function rather than call the private failure helpers.

## agentflow.py

Source: [agentflow.py](../../src/evaluator/agentflow.py).

### AgentFlow constructor

`AgentFlow(policy_graph_package, *, model, model_id=None, hook_model=None, profile_key="aws", tracking=None, workspace_store_root=None)` loads the graph immediately.

| Parameter | Meaning |
| --- | --- |
| `policy_graph_package: str \| Path` | Existing package accepted by `PolicyGraph.load`. |
| `model: BaseChatModel` | Required node-execution model instance; supplied by the caller. |
| `model_id: str \| None` | Optional model identifier passed to executor and hook construction. |
| `hook_model: BaseChatModel \| None` | Optional separate hook model; defaults to the node model. |
| `profile_key: str \| None = "aws"` | Harness registration key for both executor and hooks. Explicit `None` infers each model's provider separately. |
| `tracking: TrackingSettings \| None` | Executor tracking configuration; omitted value creates default `TrackingSettings`. |
| `workspace_store_root: str \| Path \| None` | Parent of task directories for all AgentFlow calls; set to the evaluation folder's `cases/` path for co-location. |

An invalid graph raises during construction. Harness keys should match the supplied models; the key does not configure authentication.

| Member | Inputs and output | Behavior |
| --- | --- | --- |
| `_to_run_request(request)` | Static conversion → executor `RunRequest` | Converts each attachment to `RequestDocument`; retains documents when present. Executor validation applies. |
| `run(request, tools)` | Async method → `AgentReport` | Creates an isolated workspace under its configured store using the request's task and execution IDs, opens a checkpointer, calls `create_coordinator`, runs it synchronously, and returns status plus workspace/memory/history paths. The context closes the checkpoint connection. |
| `aclose()` | Async method → `None` | Calls available synchronous `close()` methods on distinct model objects. Does not delete workspaces. |
| `__aenter__()` | Async context entry → same AgentFlow instance | No new resources are allocated by entry itself. |
| `__aexit__(*exc_info)` | Async context exit → `None` | Calls `aclose()` and does not suppress the body exception. |

Policy execution details belong to the [executor module reference](../executor/module-reference.md). There is no resume method on the evaluator AgentFlow API. Each call initializes the requested execution directory; reusing a populated directory fails. Allocate another ID for a new attempt.

The reusable assembly API is `executor.runtime.create_coordinator`, also used by the executor CLI. It receives workspace, models, checkpointer, model IDs, profile keys, native LangChain tools, and tracking settings and returns a coordinator. Workspace initialization, checkpoint lifetime, and model cleanup remain with callers. It has no evaluator imports or custom context-manager implementation.

## baseline.py

Source: [baseline.py](../../src/evaluator/baseline.py).

### BaselineDeepAgent constructor

`BaselineDeepAgent(model, *, system_prompt, max_steps)` accepts a caller-owned `BaseChatModel`, policy/instructions string, and positive graph recursion budget. A value below one raises `ValueError`. It does not load a graph, create a filesystem workspace, or configure a provider. The caller is responsible for model cleanup.

### BaselineDeepAgent.run(request, tools)

Creates a fresh DeepAgent per case, converts benchmark tools, and supplies `subagents=[]` plus the configured system prompt. Text-only requests remain a single text message. Attached documents become labeled LangChain content blocks in that initial user message: UTF-8 text for supported text media, base64 image blocks for images, and base64 file blocks for other binary content. No executor helper or document-access tool is used.

Runs `agent.stream(..., stream_mode="values")` with `recursion_limit=max_steps`, retaining the latest emitted messages. On completion it returns status `completed`, the last message's text, and serialized history. A caught streaming exception returns status `failed`, empty output, the available history, and phase/error diagnostics. Setup or input-conversion exceptions propagate to the shared evaluator. No result files are written here.

DeepAgent owns the model/tool iteration: multiple customer exchanges can occur inside a single `run`. It is not a manual loop around repeated invocations, and later `run` calls do not inherit a previous case's state. Native customer termination rules must be supplied by the integration.

## results.py

Source: [results.py](../../src/evaluator/results.py).

The package also exports `create_eval_run_dir` for locating execution artifacts before evaluation. It validates directory names, accepts an optional ID, reserves a numbered run directory when omitted, and creates `cases/`; explicit IDs fail on collision. It does not serialize results. See [run persistence](README.md#saving-results) for the complete usage example.

### save_run_results(run, output_dir, provenance)

Accepts a `BenchmarkRun`, `Path`, and JSON-serializable provenance mapping; returns a list of summary dictionaries. It resolves the output directory, requires nonnegative native integer indices/trials, pairs report/result sequences with strict length checking, and creates an exclusive directory for each case. It writes the merged `result.json`, then writes the group's `summary.json` through `save_summary`.

Inline report history takes precedence; otherwise a history artifact is read as JSON. `read_output()` supplies the saved answer. The writer preserves benchmark-specific native identifier names and component scores. It does not generate source indices, validate cross-record run IDs, copy artifacts, calculate costs, or invent provenance. Existing case directories raise `FileExistsError`; invalid identifiers, unreadable history, non-JSON values, and filesystem errors propagate to the caller. Earlier writes are not rolled back.

### save_summary(records, output_dir)

Accepts a sequence of mappings and a `Path`; creates the output directory if needed, writes the complete sequence to `summary.json`, and returns that file's `Path`. Existing summary content is replaced. A caller can combine the summary lists from several `save_run_results` calls and write one experiment-level summary.

## Current tau2 integration

These modules are outside the evaluator core. They read tau2 dataset files and use an injected customer model without importing tau2's runtime package. This is a communication smoke integration, not the remote branch's full environment/tool experiment.

### dataset.py

Source: [dataset.py](../../benchmark/integrations/tau2/dataset.py).

| Symbol | Inputs/output and behavior |
| --- | --- |
| `Tau2Task` | Frozen dataclass: `id`, `domain`, `instructions`, optional `communicate_info=()`, `raw={}`, `index=None`. Retains the source task and its full-array index. |
| `domain_tasks_path(domain, dataset_root=None)` | Returns `<root>/domains/<domain>/tasks.json`; default root is the repository's tau2 dataset data directory. |
| `load_tasks(domain, *, dataset_root=None, task_ids=None)` | Loads a task list; assigns indices before filtering; returns requested ID order when supplied. Rejects missing files, non-list top-level JSON, duplicate requested IDs, and unknown requested IDs. |
| `_instructions_text(user_scenario)` | Uses an instruction string directly, or assembles the recognized scenario fields and persona from a mapping. |
| `_to_task(raw, domain, index)` | Converts one raw task into `Tau2Task`, including communication criteria and its original source index. |

### usersim.py

Source: [usersim.py](../../benchmark/integrations/tau2/usersim.py).

| Symbol | Inputs/output and behavior |
| --- | --- |
| `ChatModel.__call__(system, messages)` | Runtime-checkable protocol for a callable returning the next simulator response as text. Messages contain role/content dictionaries. |
| `load_guidelines(path=None)` | Reads UTF-8 guidelines from the supplied path or default dataset checkout. |
| `UserSimulator(chat_model, instructions, *, guidelines=None)` | Builds the private simulator system prompt and fresh conversation list. Explicit guidelines bypass the default file read. |
| `UserSimulator.is_stop(message)` | Static substring check for `###STOP###`, `###TRANSFER###`, or `###OUT-OF-SCOPE###`. |
| `UserSimulator.respond_to(agent_message)` | Adds the agent message as simulator-side `user`, calls the model with accumulated turns, appends the reply as `assistant`, and returns it. |

Selecting custom task data does not implicitly change simulator guidelines. `UserSimulator` itself does not enforce stop or call limits; the prepared case does.

### provider.py

Source: [provider.py](../../benchmark/integrations/tau2/provider.py).

| Symbol | Inputs/output and behavior |
| --- | --- |
| `Tau2Config` | Frozen dataclass: required `domain`; defaults `task_ids=None`, `num_trials=1`, `dataset_root=None`, `max_ask_customer=20`. |
| `Tau2Case` | Frozen pair of `task: Tau2Task` and integer `trial`. |
| `Tau2Benchmark.task_id(case)` | Returns the native task ID; trial numbers are retained as benchmark metadata. |
| `Tau2PreparedCase(case, user, *, max_ask_customer)` | Sends the initial support greeting, detects an opening stop, and stores the visible opening text plus one `ask_customer` tool. |
| `Tau2PreparedCase._ask_customer(message)` | Calls the simulator until stopped or at the numeric limit. Subsequent calls return customer-unavailable text without contacting the model. |
| `Tau2PreparedCase.evaluate(report)` | Checks required communication strings against `report.read_output()`. Score is one if all required strings match, or if none are required; otherwise zero. Returns component counts, native IDs, and user/agent stop reason. |
| `Tau2Benchmark(config, chat_model)` | Stores selection settings and customer model. |
| `Tau2Benchmark.cases()` | Loads selected tasks and yields each task's zero-based trials. |
| `Tau2Benchmark.prepare_case(case)` | Creates a fresh simulator and prepared case using the configured call limit. |

Scoring does not inspect all conversation turns or evaluate database changes, tool actions, or natural-language assertions. A score of one on a case with no communication requirements is vacuous, not native task success. Failed reports are intercepted by the shared evaluator before this scoring method.

### Runner scripts

| Source / symbol | Behavior |
| --- | --- |
| [run_fake.py](../../benchmark/integrations/tau2/run_fake.py): `FakeChatModel.__call__`, `FakeAgent.run`, `main()` | Offline illustrative runner with deterministic replies and a fake agent; verifies basic integration wiring, not real model quality. |
