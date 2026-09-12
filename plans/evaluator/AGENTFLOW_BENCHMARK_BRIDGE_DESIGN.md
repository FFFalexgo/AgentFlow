# AgentFlow Benchmark Bridge Design

Status: historical design. [Current status](current_status.md) describes the implemented API and supersedes this document's implementation details. Use the [active plans](README.md) for remaining work.

Date: 2026-09-01 (updated 2026-09-04 to match the implemented core under `src/evaluator`)

The general-purpose bridge core is isolated under `src/evaluator`; benchmark-specific integrations live outside it under `benchmark/integrations/<name>/`. Work is divided into the [evaluator implementation subplans](../evaluator/README.md), while Section 17 defines the complete file layout.

This document defines the user-facing API and internal component boundary for evaluating AgentFlow or a baseline against benchmark datasets, tools, environments, simulators, and evaluators.

The bridge deliberately does not use benchmark-owned runners or orchestrators. It extracts useful benchmark components, prepares one isolated executable case at a time, runs the configured agent directly, and then calls the benchmark-owned evaluator.

Offline policy-to-graph generation and policy package construction remain upstream responsibilities and are not part of this design.

## 1. Purpose

The public operation is:

```python
run = await benchmark.evaluate(agent)
```

The user constructs a supported benchmark, constructs an agent, and calls `evaluate`. The user does not construct an adapter, session endpoint, driver, event protocol, environment wrapper, or evaluator wrapper.

The bridge minimizes integration work by requiring a benchmark integration to expose only:

- Native case enumeration.
- Preparation of one isolated executable case.
- Agent-callable wrappers around native tools and an optional simulator.
- Native evaluation of the completed case.
- Cleanup of case-owned resources.

The bridge owns case scheduling, AgentFlow invocation, result correlation, failure recording, and optional case-level concurrency.

The general-purpose bridge core (contracts, shared loop, tools, and the AgentFlow boundary) lives under `src/evaluator`. Benchmark-specific integrations are not implemented there; each lives under `benchmark/integrations/<name>/`, inherits the `Benchmark` and `PreparedCase` base classes from `src/evaluator`, and is driven by the shared `evaluate` loop. The core must never import benchmark code.

## 2. Public API

### 2.1 Common API

All supported benchmarks use the same consumer shape:

```python
agent = AgentFlow(policy_graph_package, model=agent_model)
benchmark = SupportedBenchmark(native_benchmark_config)

run = await benchmark.evaluate(agent)
```

The benchmark configuration selects benchmark-owned concerns such as dataset, split, cases, trials, seeds, simulator settings, limits, and evaluator settings. The `agent` argument is the only source of the system under test and its model settings.

`evaluate` returns separate correlated records:

```text
BenchmarkRun
  benchmark_results
  agent_reports
```

`benchmark_results` contains benchmark-owned scores and diagnostics. `agent_reports` contains AgentFlow or baseline execution outcomes and references to the artifacts the agent already persisted (usage, trajectory, and errors are read from those artifacts rather than copied inline). Corresponding records share one bridge-generated `run_id`, but their ownership is not merged. Provider-native case and trial identifiers remain inside the benchmark result when the provider defines them.

To support a benchmark, a developer implements its public benchmark class and the benchmark-specific side of the prepared-case boundary. The implementation must:

- Retain the benchmark's native configuration and enumerate its selected native cases.
- Prepare fresh isolated native state for one selected case execution.
- Build the agent-visible `AgentRequest`.
- Wrap authoritative native tools and an optional simulator as case-scoped callable tools.
- Record the native trajectory and state required by the provider evaluator.
- Call the authoritative provider evaluator after agent execution.
- Release case-owned resources after success or failure.
- Expose `evaluate(agent)`, delegating scheduling and agent execution to the shared `evaluate` loop.

The concrete class has this conceptual shape without requiring a shared base class:

```python
class SupportedBenchmark(Benchmark):
    def cases(self) -> Iterable[Any]:
        ...

    def prepare_case(self, case: Any) -> PreparedCase:
        ...

    # evaluate is provided by the Benchmark base class and drives the shared loop.
```

The benchmark-support developer does not implement another runner, scheduler, AgentFlow execution path, result correlator, retry mechanism, or concurrency framework. `Benchmark.evaluate` is concrete and delegates to the shared `evaluate` loop, so a subclass only implements `cases` and `prepare_case`. Sections 4 and 5 define the `Benchmark`, `PreparedCase`, and shared evaluation-loop contracts used by these implementations.

The following initial benchmark classes are concrete examples of this same API and developer contract.

#### 2.1.1 tau2

```python
agent = AgentFlow(policy_graph_package, model=agent_model)
benchmark = Tau2Benchmark(tau2_config)

run = await benchmark.evaluate(agent)
```

`Tau2Benchmark` imports and uses tau2's task loaders, domain environment factories, tool definitions and implementations, user simulator, state initialization, message models, and evaluators.

It does not call the tau2 runner or orchestrator and does not register AgentFlow as a tau2 native agent. For every selected task and trial, it creates a fresh tau2 environment, wraps tau2 environment tools as AgentFlow-callable tools, exposes the tau2 user simulator as an `ask_customer` tool, runs AgentFlow directly, and calls the tau2 evaluators on the recorded native trajectory and final environment state.

#### 2.1.2 SOP-Bench

```python
agent = AgentFlow(policy_graph_package, model=agent_model)
benchmark = SOPBench(sop_bench_config)

run = await benchmark.evaluate(agent)
```

`SOPBench` imports and uses SOP-Bench's SOP text, cases, tool specifications, mock tool implementations, ground truth, and evaluator.

It does not call the SOP-Bench runner. For each selected task, it builds an agent request from the agent-visible SOP and task input, wraps the task's tools as AgentFlow-callable tools, runs AgentFlow directly, and calls the SOP-Bench evaluator on the terminal output and recorded native tool trajectory.

#### 2.1.3 Smart Dispute

```python
agent = AgentFlow(policy_graph_package, model=agent_model)
benchmark = SmartDisputeBenchmark(smart_dispute_config)

run = await benchmark.evaluate(agent)
```

`SmartDisputeBenchmark` uses approved internal case loaders, environment factories, tools, simulator facilities when present, trajectory types, and evaluators.

It does not call the existing Smart Dispute orchestration loop. Each trial receives fresh internal state and only approved agent-visible inputs and callable capabilities. Proprietary source data, evaluator inputs, credentials, and privileged state remain inside the prepared case and never enter the AgentFlow request or report.

### 2.2 Baseline comparison

The benchmark object does not change for a baseline run:

```python
agentflow_run = await benchmark.evaluate(agentflow)
baseline_run = await benchmark.evaluate(baseline_agent)
```

Each run prepares fresh case state. Both agents receive the same cases, seeds, visible inputs, callable tools, simulator behavior, limits, and evaluator. Only the configured agent changes.

## 3. Scope boundary

```mermaid
flowchart LR
    subgraph UPSTREAM[Upstream and out of scope]
        POLICY[Policy and SOP sources]
        P2G[Policy-to-graph generation]
        PACKAGE[PolicyGraphPackage]
        POLICY --> P2G --> PACKAGE
    end

    subgraph PROVIDER[Benchmark-owned components]
        CASES[Cases]
        ENV[Environment factory]
        NATIVE[Native tools]
        SIM[Optional simulator]
        EVAL[Evaluator]
    end

    subgraph BRIDGE[Bridge-owned under src/evaluator]
        BENCHMARK[Supported benchmark]
        PREPARE[prepare_case]
        RUNNER[Generic evaluation loop]
        CORRELATE[BenchmarkRun correlation]
        BENCHMARK --> PREPARE --> RUNNER --> CORRELATE
    end

    subgraph AGENT[Agent-owned]
        FLOW[AgentFlow or baseline]
        EXECUTOR[Execution engine]
        REPORT[AgentReport]
        FLOW --> EXECUTOR --> REPORT
    end

    CASES --> PREPARE
    ENV --> PREPARE
    NATIVE --> PREPARE
    SIM --> PREPARE
    PACKAGE --> FLOW
    PREPARE -->|AgentRequest and callable tools| FLOW
    REPORT --> EVAL
    PREPARE -->|Hidden native state and trajectory| EVAL
    EVAL --> CORRELATE
```

The bridge replaces benchmark orchestration, not benchmark semantics. Benchmark-owned cases, environments, tools, simulators, and evaluators remain authoritative.

The agent never receives gold answers, evaluation assertions, hidden simulator objectives, credentials, or privileged environment state.

## 4. Core contracts

The bridge has five runtime concepts:

- `Benchmark`.
- `PreparedCase`.
- `AgentRequest`.
- Agent-callable `Tool` values (`EvaluatorTool`).
- Separate `AgentReport` and `BenchmarkResult` records collected in `BenchmarkRun`.

### 4.1 Benchmark

A benchmark integration subclasses the `Benchmark` abstract base class and implements two operations; `evaluate` is inherited:

```python
class Benchmark(ABC):
    @abstractmethod
    def cases(self) -> Iterable[Any]:
        ...

    @abstractmethod
    def prepare_case(self, case: Any) -> PreparedCase:
        ...

    async def evaluate(self, agent: Agent) -> BenchmarkRun:
        ...  # provided: delegates to the shared evaluate loop
```

The native case type remains benchmark-specific and is typed as `Any` at the boundary. The bridge does not define a universal case ontology or copy native benchmark configuration into a shared schema.

`cases` applies the benchmark's selected dataset, split, case, repetition, and seed configuration and yields one native case value for each configured execution.

`prepare_case` creates all mutable state required for one isolated run. It is the only benchmark-specific runtime integration boundary.

### 4.2 PreparedCase

`PreparedCase` is an abstract base class that owns one case's live native state:

```python
class PreparedCase(ABC):
    def __init__(self, request: AgentRequest, tools: Sequence[Tool]) -> None:
        self.request = request
        self.tools = tools

    @abstractmethod
    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        ...

    def close(self) -> None:  # default no-op; override when the case holds resources
        ...
```

A prepared case may retain:

- The native case object.
- A mutable environment or database.
- Native tool objects.
- Simulator state.
- Native messages and trajectory records.
- Gold data and evaluator assertions.
- Temporary resources required by tool execution.

Only `request` and `tools` cross into the agent. Hidden native state remains accessible to tool closures and the evaluator but is not placed in agent-visible inputs.

`close` releases case-owned resources and must be safe after success or failure. It need not make the benchmark's entire runtime durable or resumable.

### 4.3 AgentRequest

`AgentRequest` contains the runtime correlation value and agent-visible input:

```text
AgentRequest
  run_id
  text
  documents
```

`run_id` is bridge metadata used to correlate the agent report with the benchmark result. It is not added to the model prompt. `text` and `documents` form the model-visible input. Each document is a `RequestDocumentSpec` (`name`, `media_type`, `content`). Benchmark-specific limits remain in benchmark configuration and are enforced by its tools. The initial integrations do not require a separate conversation-history field.

The request excludes:

- Gold outputs.
- Evaluator assertions.
- Hidden simulator objectives.
- Reference action sequences.
- Secret environment state.
- Provider credentials.

### 4.4 Tool

Every benchmark capability exposed to the agent is described by an `EvaluatorTool` (aliased as `Tool`), a small frozen dataclass in `evaluator.tools`:

```text
EvaluatorTool
  name
  description
  func            # authoritative native implementation (or a trajectory-recording wrapper)
  args_schema     # native tool schema; inferred from func when omitted
```

The provider integration wraps a native tool as an `EvaluatorTool` whose `func` calls the authoritative native implementation and records any native request and result objects needed by the evaluator. `evaluator.tools.build_base_tool` / `build_base_tools` convert these into the LangChain `BaseTool` values the executor currently consumes; this conversion is the only place the LangChain coupling lives, isolating it from the benchmark-facing contracts. `build_base_tools` also rejects duplicate tool names.

Tool errors remain explicit. The wrapper must not silently coerce invalid inputs, fabricate results, or bypass native state synchronization.

An AgentFlow-owned tool already available through the policy graph package does not need a benchmark wrapper. A benchmark-owned environment, retrieval operation, workflow, or simulator is wrapped as a case tool.

### 4.5 Simulator as a tool

A stateful user simulator is exposed through a normal callable tool, for example:

```python
ask_customer(message: str) -> str
```

The wrapper owns simulator state for the prepared case. It may execute simulator-owned tools against the native environment before returning the next user message. It records the native conversation and stop state required by the evaluator.

The agent decides when it needs another simulator turn. This avoids paying for unnecessary orchestrator turns and keeps conversational control inside the policy graph.

The simulator wrapper must enforce provider limits and stop behavior. Once the simulator terminates, further calls return an explicit stopped condition or fail according to the benchmark integration's contract.

### 4.6 Agent

AgentFlow and a baseline expose the same evaluation operation:

```python
async run(
    request: AgentRequest,
    tools: list[Tool],
) -> AgentReport
```

For AgentFlow, `run` creates one isolated execution workspace from the existing validated `PolicyGraphPackage`, makes the prepared tools available to the graph executor, runs the graph to a terminal state, and returns an `AgentReport`. The injected model client is released once per run through `AgentFlow.aclose()` (and async-context-manager support), not per case.

The bridge does not generate, assemble, publish, or redesign the policy package.

### 4.7 Results

`AgentReport` contains agent-owned information and is intentionally lean: instead of copying execution detail, it references the artifacts the agent already persisted.

- The shared `run_id` copied from `AgentRequest`.
- Terminal `status`.
- Terminal `output` (or, when empty, read from the referenced `memory` artifact via `read_output`).
- `artifacts`: a mapping of names to paths. For AgentFlow: `workspace`, `memory`, and `history`. Usage, the tool trajectory, and per-node errors are read from these artifacts.
- `diagnostics`: a mapping for failure phase and error detail.

`BenchmarkResult` contains provider-owned information:

- The shared `run_id`.
- `native_ids`: any provider-native identifiers (including evaluator version when the provider records one).
- `score`.
- `score_components`: optional reward breakdown.
- `terminal_reason`.
- `diagnostics`.

`BenchmarkRun` collects both without merging ownership:

```text
BenchmarkRun
  benchmark_results: list[BenchmarkResult]
  agent_reports: list[AgentReport]
```

## 5. Generic evaluation loop

The shared loop is intentionally small:

```python
async def evaluate(
    benchmark: Benchmark,
    agent: Agent,
) -> BenchmarkRun:
    benchmark_results = []
    agent_reports = []

    for native_case in benchmark.cases():
        prepared = benchmark.prepare_case(native_case)
        try:
            report = await agent.run(
                request=prepared.request,
                tools=prepared.tools,
            )
            result = prepared.evaluate(report)
        finally:
            prepared.close()

        agent_reports.append(report)
        benchmark_results.append(result)

    return BenchmarkRun(
        benchmark_results=benchmark_results,
        agent_reports=agent_reports,
    )
```

Production code must record preparation, execution, evaluation, and cleanup failures explicitly rather than losing earlier failure context. This does not require another orchestration abstraction.

Case-level concurrency may run multiple iterations in parallel only when every prepared case owns isolated mutable state and the configured agent supports independent workspaces. Concurrency changes scheduling, not the provider contract.

V1 does not retry a failed case in place. A repeat explicitly requested by benchmark configuration prepares fresh state and receives a new `run_id`.

## 6. Supported benchmark shapes

| Shape | Native components | Prepared agent inputs | Evaluation source |
|---|---|---|---|
| Static dataset | Cases and ground truth | Request and optional stateless tools | Expected output or assertions |
| Environment dataset | Cases, environment factory, and tools | Request and wrapped environment tools | Final environment state and trajectory |
| Simulator dataset | Cases, environment, tools, and simulator | Request, environment tools, and simulator tool | Final state, conversation, and trajectory |
| Hybrid dataset | Static cases plus tools, retrieval, services, or simulator | Request and selected callable capabilities | Provider-defined combination |

All shapes use the same generic evaluation loop. Optional components change only how `prepare_case` constructs the executable case.

## 7. tau2 component mapping

The existing `feat/tau2` experiment demonstrates the intended runtime model:

1. Load tau2 tasks with the native domain task loader.
2. Create a fresh native environment and apply the task's declared initial state.
3. Convert each native environment tool into an AgentFlow-callable tool.
4. Record native tau2 tool-call and tool-result messages around each invocation.
5. Build the native tau2 user simulator and expose it as `ask_customer`.
6. Run the AgentFlow policy graph directly.
7. Call tau2's environment and action evaluators on the native trajectory.
8. Persist separate agent and benchmark records.

The production bridge should retain this component flow while removing experiment-only mechanisms:

- No hardcoded sibling repository path.
- No `sys.path` mutation.
- No module-level domain configuration.
- No monkeypatching AgentFlow module functions.
- No benchmark-specific output-writing loop.
- No duplicated Retail and Telecom orchestration scripts.

Tau2 domain differences belong in `prepare_case` functions or small native-tool wrappers, not in separate orchestration frameworks.

## 8. SOP-Bench component mapping

`SOPBench.prepare_case` should:

1. Load the native SOP and selected native task.
2. Retain ground truth and evaluator inputs as hidden state.
3. Convert the native task input and allowed SOP context into `AgentRequest`.
4. Wrap the native tool implementations using their authoritative schemas.
5. Record native tool calls and results required by SOP-Bench metrics.
6. Return a prepared case whose `evaluate` method invokes the native evaluator.

SOP-Bench's CLI, model loop, worker orchestration, and output writer are not part of the bridge.

## 9. Smart Dispute component mapping

`SmartDisputeBenchmark.prepare_case` should:

1. Load one approved internal case and fresh environment state.
2. Retain proprietary evidence, evaluator assertions, and privileged state as hidden data.
3. Build an `AgentRequest` containing only approved agent-visible inputs.
4. Wrap approved internal tools, retrieval operations, workflows, and simulator facilities as callable tools.
5. Record the native trajectory and final state needed for evaluation.
6. Return a prepared case whose `evaluate` method invokes the approved internal evaluator.

The bridge must preserve access controls and must not serialize proprietary hidden state into workspaces, prompts, logs, reports, or exceptions.

## 10. Ownership

| Concern | Owner |
|---|---|
| Dataset and case selection | Benchmark provider |
| Native case and schema definitions | Benchmark provider |
| Environment initialization and mutable state | Prepared case using provider components |
| Native tool and simulator behavior | Benchmark provider |
| Native tool and conversation trajectory | Prepared case |
| Gold data and evaluation rules | Benchmark provider |
| Case scheduling and optional concurrency | Bridge |
| Agent-visible request construction | Benchmark integration |
| Graph execution, model use, and agent trace | AgentFlow |
| Benchmark score | Benchmark evaluator |
| Result correlation | Bridge |

The bridge may call provider components but must not reinterpret their business rules or reproduce their evaluator logic.

## 11. Failure and cleanup behavior

- Case preparation validates required components before agent execution.
- A prepared case owns all mutable native state for one case execution.
- Tool failures preserve the provider's explicit error status.
- Agent failure produces a failed `AgentReport`.
- The provider evaluator may evaluate a failed run when its contract supports partial trajectories.
- Evaluation failure is recorded separately from agent failure.
- `PreparedCase.close` runs after success or failure.
- Cleanup failure does not overwrite the primary execution or evaluation failure.
- V1 does not resume a partially executed case or retry calls against the same mutable environment.

## 12. Bridge requirements

| ID | Requirement |
|---|---|
| BR-001 | `Tau2Benchmark`, `SOPBench`, and `SmartDisputeBenchmark` must expose `evaluate(agent) -> BenchmarkRun` |
| BR-002 | The bridge must run the configured agent directly and must not require a benchmark-owned runner or orchestrator |
| BR-003 | A benchmark integration must expose native cases and prepare one isolated executable case at a time |
| BR-004 | Only agent-visible request data and callable tools may enter agent execution |
| BR-005 | Gold data, evaluator assertions, hidden simulator objectives, credentials, and privileged state must remain in the prepared case |
| BR-006 | Wrapped tools must call authoritative native implementations and preserve native inputs, outputs, errors, and state transitions needed by evaluation |
| BR-007 | A stateful simulator may be exposed as a callable tool owned by one prepared case |
| BR-008 | Benchmark evaluation must remain provider-owned and run after agent execution against native state and trajectories |
| BR-009 | `AgentReport` and `BenchmarkResult` must remain separate but correlatable |
| BR-010 | Every case execution must receive fresh mutable environment and simulator state |
| BR-011 | Case cleanup must run after success or failure |
| BR-012 | A repeated case execution must prepare fresh state and use a new `run_id` |
| BR-013 | Benchmark, dataset, tool, simulator, evaluator, policy package, agent, and model versions must be recordable |
| BR-014 | The same prepared-case path must support AgentFlow and baseline agents |
| BR-015 | Benchmark-specific code must be limited to case loading, preparation, native component wrapping, and evaluation |
| BR-016 | The general-purpose bridge core must live under `src/evaluator`; benchmark-specific integrations must live outside it under `benchmark/integrations/<name>/` |
| BR-017 | Benchmark-specific dependencies must be imported only by their corresponding benchmark integration package |
| BR-018 | `src/evaluator` may depend on public executor APIs; the executor must not depend on `src/evaluator`. Benchmark integrations depend on the `src/evaluator` contracts, but `src/evaluator` must never import a benchmark integration |

## 13. Required AgentFlow capabilities

| ID | Required capability |
|---|---|
| AF-001 | AgentFlow must accept one `AgentRequest` and a set of case-scoped callable tools |
| AF-002 | AgentFlow must create an isolated workspace for every case execution |
| AF-003 | AgentFlow must run an existing validated `PolicyGraphPackage` without constructing it in the bridge |
| AF-004 | AgentFlow must validate required package tools against available package-owned and case-scoped tools before execution |
| AF-005 | AgentFlow must return a lean `AgentReport` with terminal status, output, and references to the persisted workspace artifacts (`workspace`, `memory`, `history`); usage, tool trajectory, and errors are read from those artifacts rather than copied inline |
| AF-006 | AgentFlow must not receive or inspect prepared-case hidden state except through declared tool results |
| AF-007 | Independent AgentFlow workspaces must be safe for configured case-level concurrency |

## 14. Non-functional constraints

- Prefer plain provider functions and small stateful prepared-case objects.
- Do not introduce adapter hierarchies, factories, registries, or dependency-injection frameworks.
- Avoid module-level mutable benchmark configuration and monkeypatching.
- Preserve provider schemas and native trajectory fidelity at evaluation boundaries.
- Validate and bound case inputs, tool arguments, tool outputs, simulator turns, and agent outputs.
- Keep credentials outside agent requests, workspaces, reports, and generated exceptions.
- Keep unit tests deterministic and offline with small fake provider components.
- Mark live simulator, model, service, and proprietary integration tests separately.
- Record observations, benchmark interpretations, and recommendations separately.

## 15. Out of scope

The benchmark bridge does not define or implement:

- Policy ingestion or policy-to-graph generation.
- Policy graph authoring, package construction, or publication.
- A native benchmark runner or orchestrator.
- A benchmark-native agent interface.
- A bridge session endpoint or event protocol.
- Benchmark business rules.
- Native tool implementations.
- Simulator behavior.
- Gold data or evaluator assertions.
- A universal case, task, tool, or evaluator ontology.
- Durable case execution, replay, or in-place recovery.
- Infrastructure scheduling across machines.
- Provider-specific media codecs or real-time full-duplex interaction.

## 16. Design invariants

1. The consumer API is `await benchmark.evaluate(agent)`.
2. The bridge owns the generic case loop.
3. Benchmark-owned runners and orchestrators are not used by the initial integrations.
4. A benchmark integration exposes native cases and prepares one isolated executable case at a time.
5. A prepared case owns native mutable state, wrapped tools, optional simulator state, native trajectories, and evaluation inputs.
6. Only the prepared request and callable tools enter the agent.
7. The agent runs directly and returns an agent-owned report.
8. The prepared case calls the authoritative provider evaluator after agent execution.
9. Agent and benchmark records remain separate and correlatable.
10. A simulator is a case-scoped callable capability, not an external conversation orchestrator.
11. Benchmark-specific code does not implement another execution loop.
12. Baseline comparisons prepare fresh equivalent case state and change only the agent.
13. Repeated case executions start from fresh state with a new `run_id`.
14. Offline policy package construction remains upstream and outside bridge scope.
15. The general-purpose bridge core (contracts, evaluation loop, tools, and AgentFlow adaptation) lives under `src/evaluator`; benchmark integrations live outside it under `benchmark/integrations/<name>/`.
16. The dependency direction is: benchmark integrations depend on the `src/evaluator` core, and the core depends on public executor and benchmark APIs; the executor does not depend on evaluator code, and the core never imports a benchmark integration.

## 17. Package isolation and code file plan

`src/evaluator` is the general-purpose bridge core. It contains no benchmark-specific code. The core (contracts, shared loop, tools, and the AgentFlow boundary) is implemented:

```text
src/evaluator/
  __init__.py      # implemented
  contracts.py     # implemented
  tools.py         # implemented
  evaluate.py      # implemented
  agentflow.py     # implemented
```

Benchmark-specific integrations live outside the core, one package per benchmark under `benchmark/integrations/<name>/`:

```text
benchmark/integrations/
  tau2/            # Tau2Benchmark / Tau2PreparedCase (implemented)
  <sop_bench>/     # pending
  <smart_dispute>/ # pending
```

The core files have the following responsibilities:

| File | Responsibility |
|---|---|
| `src/evaluator/__init__.py` | Export the stable core consumer API without importing benchmark-specific modules or initializing external clients |
| `src/evaluator/contracts.py` | Define `Benchmark`, `PreparedCase`, `Agent`, `AgentRequest`, `RequestDocumentSpec`, `AgentReport`, `BenchmarkResult`, and `BenchmarkRun`, and re-export `Tool` from `tools` |
| `src/evaluator/tools.py` | Define `EvaluatorTool` and the `build_base_tool` / `build_base_tools` conversion to LangChain `BaseTool`, isolating the executor/LangChain coupling |
| `src/evaluator/evaluate.py` | Implement the shared `evaluate` loop, case preparation, result correlation, failure recording, and guaranteed cleanup |
| `src/evaluator/agentflow.py` | Implement the public `AgentFlow` evaluation boundary over the existing executor and convert executor outcomes into `AgentReport` |

Each benchmark package under `benchmark/integrations/<name>/` implements its `Benchmark` subclass, `PreparedCase` subclass, native tool wrappers, optional simulator wrapper, trajectory recording, and evaluator call, importing only its own benchmark dependencies and the shared `evaluator` contracts.

The public imports are intended to be:

```python
from evaluator import AgentFlow
from benchmark.integrations.tau2 import Tau2Benchmark
```

`evaluator.__init__` exports only the shared core and must not import any benchmark integration. This keeps the core package importable when a benchmark dependency or proprietary integration is unavailable. Each benchmark package imports only its own dependencies and the shared evaluator contracts.

No separate adapter hierarchy, provider registry, factory package, runner package, error module, or configuration module is planned for V1. A concrete baseline needs no benchmark package when it already implements the shared `Agent.run` contract.

### 17.1 Test file plan

Core tests mirror the core boundary under `tests/evaluator`:

```text
tests/evaluator/
  test_evaluate.py
  test_agentflow.py
```

| File | Required coverage |
|---|---|
| `tests/evaluator/test_evaluate.py` | Shared loop, `run_id` correlation, preparation failure, agent failure, evaluation failure, cleanup, fresh repeated cases, and deterministic ordering using small fake providers |
| `tests/evaluator/test_agentflow.py` | Request and tool conversion, isolated workspace creation, executor failure mapping, report construction, and no hidden provider-state leakage |

Benchmark-integration tests live with their integration under `benchmark/integrations/<name>/tests/` (for example `benchmark/integrations/tau2/tests/test_provider.py`) and cover native case preparation, fresh environment state, tool wrapping, simulator behavior, native trajectory fidelity, and evaluator invocation for that benchmark.

Core unit tests use small provider fakes and remain offline. Tests requiring real benchmark packages, model calls, services, or proprietary data are marked and run separately.

### 17.2 Implementation order

1. Implement `contracts.py`, `tools.py`, `evaluate.py`, and `test_evaluate.py` with a fake provider and fake agent.
2. Implement `agentflow.py` and `test_agentflow.py` against existing public executor APIs.
3. Implement the tau2 integration under `benchmark/integrations/tau2/` and its focused tests, using the existing `feat/tau2` experiment only as evidence for native component mappings.
4. Implement the SOP-Bench integration under `benchmark/integrations/` and its focused tests.
5. Implement the Smart Dispute integration under `benchmark/integrations/` and its focused tests inside the approved internal environment.
6. Export only the stable core names from `evaluator.__init__` and verify that importing `evaluator` does not import any benchmark package.

Each step must pass its focused offline tests before the next benchmark integration is added. This sequence establishes the generic boundary before introducing benchmark-specific code.

## 18. Initial implementation decisions

The following decisions were made while implementing the shared core:

- The callable tool boundary uses a small project-owned `EvaluatorTool` dataclass, converted to a LangChain `BaseTool` at the `evaluator.tools` boundary rather than exposing `BaseTool` in the benchmark-facing contracts.
- Provider model lifecycle is once-per-run: `AgentFlow.run` does not close the model, and `AgentFlow` exposes `aclose()` plus async-context-manager support so the caller releases the shared client once after the whole run (`async with AgentFlow(...) as agent:`). For a Bedrock (`boto3`) client this is effectively a no-op, so callers are not required to use the context manager today.
- `prepare_case`, `PreparedCase.evaluate`, and `PreparedCase.close` are synchronous; only `Agent.run` and the shared `evaluate` are async. Async provider variants are deferred until a provider needs them.

Open decisions for the provider integrations:

- How configured case concurrency is bounded and how result ordering is preserved.
- How partial trajectories are passed to evaluators after agent or tool failure.
- How simulator stop and input-unavailable conditions are represented consistently without hiding provider-native status.

These decisions do not reopen benchmark-owned orchestration or the removed session-event design.
