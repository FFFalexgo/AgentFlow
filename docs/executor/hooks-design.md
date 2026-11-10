# Lifecycle hooks

Lifecycle hooks are human-authored code that runs at fixed points in an execution. They are configured in `overlay.json`, not in the AI-generated `graph.json`.

There are two hook families, both extending the shared `executor.hook.Hook` base:

| Family | Base class | Phases | Runs |
| --- | --- | --- | --- |
| Graph hooks | `GraphHook` | `pre_run`, `post_run` | Once before the first graph node and once after the graph reaches a terminal status. |
| Node hooks | `NodeHook` | `pre_node`, `post_node` | Around one specific graph node. |

## Configuration

```json
{
  "hooks": {
    "pre_run": "hooks/runtime_hooks.py:PreRunHook",
    "post_run": "hooks/runtime_hooks.py:PostRunHook"
  },
  "nodes": {
    "check_ei_cap": {
      "guidance": "...",
      "hooks": {
        "pre_node": "hooks/ei.py:PrepareEiInputs",
        "post_node": "hooks/ei.py:VerifyEiResult"
      }
    }
  }
}
```

Both objects and every field are optional and closed. Each value is a hook class reference in `<relative-python-file>:<class-name>` form. There is at most one class per phase per slot.

The referenced file must be inside the policy package and must not be a symlink. A class configured under `hooks` must be a concrete `GraphHook` subclass; a class configured under `nodes.<node_id>.hooks` must be a concrete `NodeHook` subclass. A mismatch fails the attempt with `HookError`.

Hook source files are copied into the execution workspace audit snapshot during initialization. Run and resume load the audited copy so later source changes cannot alter an existing execution.

## Adding a hook

1. Create a Python file inside the policy package, normally under `hooks/`.
2. Subclass `GraphHook` or `NodeHook` depending on where the hook attaches.
3. Implement `attempt()` and return `HookResult`, or `HookResultWithDecision` for a `pre_node` hook that feeds a `no_llm` decide node (see [Decision hooks](#decision-hooks)). A `no_llm` `pre_node` hook supplies its payload through `structured_result` (see [Structured hooks](#structured-hooks)).
4. Reference the class from `overlay.json` using `<relative-python-file>:<class-name>`.
5. Validate the policy package before running it.

Hook authors do not instantiate `Hook`, `HookExecutor`, or `NodeExecutor`. `HookExecutor` loads the configured class and constructs it when the corresponding phase runs.

## Supported author API

The supported hook-authoring surface is intentionally small:

| API | Available on | Purpose |
| --- | --- | --- |
| `attempt()` | both | Required method containing the hook behavior. It must return `HookResult`, or `HookResultWithDecision` for a decision hook. |
| `invoke_agent(instruction, resource_paths=(), include_request=False, tools=(), skills=(), model_profile="hook", agent_type=ExecutorType.deepagent)` | both | Optional helper that invokes one bounded agent and returns `HookResult`. It may be called once per attempt. `model_profile` names the provider profile whose model runs the agent; the hook author chooses it. `agent_type` selects the agent runtime; only `deepagent` is implemented, `reactagent` is a placeholder that raises `HookError`, and `no_llm` is rejected. |
| `invoke_base_model(messages, output_schema, *, model_profile="hook", max_attempts=1, validate=None)` | both | Calls the profile's model directly, without an agent. The model is forced to call one tool named after the Pydantic `output_schema` (its JSON schema is the tool parameters), and the arguments are validated into an instance. A missing tool call, a validation failure, or an exception from `validate(instance, is_last_attempt)` retries with 1s/2s/4s backoff, up to `max_attempts` calls; `validate` returns the final result (default: the instance). Shares the once-per-attempt limit with `invoke_agent()`; every model call is recorded as the hook attempt's attribution and usage. |
| `self.workspace` | both | Live `ExecutionWorkspace`. Use `list_resources()` and `read_resource()` for graph resources, or `list_request_documents()` and `read_request_document()` for request documents. |
| `self.phase` | both | `pre_run`, `post_run`, `pre_node`, or `post_node`. |
| `self.hook_attempt` | both | One-based attempt number for this hook slot. |
| `self.node_id` | `NodeHook` | The graph node this hook is attached to. |
| `self.node_attempt` | `NodeHook` | The completed node attempt number for `post_node`; `None` for `pre_node`. |
| `self.node_result` | `NodeHook` | The recorded node result mapping for `post_node`; `None` for `pre_node`. |
| `prompt_context()` | both | Overridable list of `(label, value)` facts prefixed to the hook agent's system prompt. |
| `HookResult.summary` | both | Required summary of what the hook did. |
| `HookResult.memory` | both | Optional validated memory delta, the same shape a node result carries. |

Model objects, model IDs, harness profile keys, checkpointers, usage callbacks, and underscore-prefixed methods are executor-owned implementation details. Hook code must not depend on them.

### Supported hook behavior

A hook may:

- Read graph resources and request documents through the supported `self.workspace` methods when deterministic Python needs their content.
- Read the completed node result through `self.node_result` in a `post_node` hook.
- Perform deterministic Python work.
- Call any number of ordinary helper functions defined in the same file or imported from installed packages.
- Call `invoke_agent()` once with exact graph resources, optional request access, resolved Python tools, and workspace skill names when model work is required.
- Return a memory replacement through `HookResult`.
- Raise an exception to fail the current hook attempt.

### Unsupported hook behavior

Hook authors should not:

- Override `Hook.__init__()` or `NodeHook.__init__()`.
- Write memory or `node-history.json` directly.
- Change graph routing, attempt counters, or execution status.
- Mutate `self.node_result`; it is a read-only view of the recorded result.
- Construct or call `NodeExecutor` or `ExecutionCoordinator`.
- Call underscore-prefixed `Hook` or `HookExecutor` methods.
- Access executor-owned model, profile, checkpoint, or usage state.
- Invoke the hook agent more than once per attempt.
- Use absolute paths or parent traversal in attachment references.
- Perform work with side effects at module import time.

These restrictions define the supported contract, not a security boundary. Hook modules execute as trusted Python in the application process, so unsupported direct access remains technically possible and can break persistence or replay guarantees.

## Hook contract

The executor exposes four author-facing types:

```python
from abc import ABC, abstractmethod

from pydantic import BaseModel, ConfigDict

from executor.node import SummaryText


class HookResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: SummaryText
    memory: str | None = None


class Hook(ABC):
    @abstractmethod
    def attempt(self) -> HookResult:
        """Execute one hook attempt."""


class GraphHook(Hook):
    """Runs once before or after the graph."""


class NodeHook(Hook):
    """Runs before or after one graph node."""
```

`HookExecutor` constructs the hook and supplies `phase`, `workspace`, and `attempt`, plus `node_id`, `node_attempt`, and `node_result` for node hooks.

The hook returns a summary and may return a memory delta. `HookExecutor` validates the result, applies the delta atomically, and records the result in `node-history.json`.

`memory=None` leaves memory unchanged. A delta sets predefined values, adds or updates working variables, and appends prose; it cannot replace the document, rename or remove a predefined variable, or discard prose another writer recorded. A full replacement used to be accepted and silently deleted every variable it did not render.

## Decision hooks

A `no_llm` decide node has no agent to choose its outcome, so its `pre_node` hook selects the branch. That hook returns `HookResultWithDecision` and sets `decision` to one key of the node's `branches`. The `no_llm` builder reads the latest completed `pre_node` result; a null `decision` leaves the node without a branch and fails its attempt.

```python
from executor.hook import HookResultWithDecision, NodeHook


class RouteByMemory(NodeHook):
    def attempt(self) -> HookResultWithDecision:
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        branch = "escalate" if "Amount: over" in memory else "approve"
        return HookResultWithDecision(
            summary=f"Routed {self.node_id} to {branch}.",
            decision=branch,
        )
```

Only `no_llm` decide nodes accept a `decision`. A hook on any other node, including a `deepagent` or `reactagent` decide node, validates against plain `HookResult`, so a `decision` fails the hook attempt with `HookError`.

## Structured hooks

A `no_llm` node with an `output_schema` has no agent to produce its payload, so its `pre_node` hook supplies it. `HookResult.structured_result` is always null. The hook builds its result class from the node's `output_schema` with `build_hook_result_model()` and returns an instance of it. A decide node's hook also passes its branch names and sets `decision`. The `no_llm` builder copies the payload into the node result and fails the attempt when the hook result has none.

```python
from executor.hook import NodeHook
from executor.hook.hook import build_hook_result_model
from executor.utils import format_hook_id


class CountRecords(NodeHook):
    def attempt(self):
        model = build_hook_result_model(
            format_hook_id(self.phase, self.node_id),
            None,
            self.workspace.graph.output_schema(self.node_id),
        )
        return model(summary="Counted.", structured_result={"count": 2})
```

A hook that sets `structured_result` on a node without an `output_schema` fails the hook attempt with `HookError`.

## Deterministic examples

A graph hook:

```python
from executor.hook import GraphHook, HookResult


class PreRunHook(GraphHook):
    def attempt(self) -> HookResult:
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        return HookResult(
            summary="Prepared execution memory.",
            memory=f"{memory.rstrip()}\n\n## Preparation\nReady.\n",
        )
```

A node hook that inspects the result its node just produced:

```python
from executor.hook import HookResult, NodeHook


class VerifyEiResult(NodeHook):
    def attempt(self) -> HookResult:
        structured = self.node_result.get("structured_result", {})
        if structured.get("ytd_ei", 0) > 1077.48:
            raise ValueError("Reported YTD EI exceeds the statutory maximum.")
        return HookResult(
            summary=f"Verified {self.node_id} attempt {self.node_attempt}.",
        )
```

The overlay references these classes directly. No separate `pre_run` or `pre_node` function or alias is needed.

## Optional agent use

A hook may run deterministic Python only or call its provided Deep Agent once:

```python
from executor.hook import GraphHook, HookResult


class PreRunHook(GraphHook):
    def attempt(self) -> HookResult:
        return self.invoke_agent(
            "Extract the paystub values and add them to execution memory.",
            resources=["cpp-limits-2026.csv"],
            include_request=True,
            skills=["paystub-ocr"],
        )
```

Resource paths are exact paths relative to workspace `resources/`. Each path should appear once in the sequence; the executor does not deduplicate hook-authored selections. The executor rejects traversal, missing resources, more than ten selected paths, and more than 20 MiB of total data. With `include_request=True`, the hook agent receives `list_request_documents` and `read_request_document`; the default exposes neither request tool.

`skills` contains human-facing skill directory names such as `paystub-ocr`, not filesystem paths. The hook looks up each name in the skill registry created when the workspace was initialized or loaded. Only selected skills are mounted under the virtual `/skills` directory and granted read permission. Missing or unsafe names fail the hook attempt; repeated names are mounted once.

`tools` contains already-created LangChain tools, callables, or supported tool dictionaries. The hook passes them directly to Deep Agent. Tools are trusted hook code and are not resolved or sandboxed by `ExecutionWorkspace`.

The base `Hook` constructs this agent itself. It uses `HookResult` as the structured response and gives the model read-only access to permitted workspace and selected skill paths. Its system prompt opens with the labelled facts returned by `prompt_context()`, which `NodeHook` extends with the target node and node attempt. Any memory replacement is returned to `HookExecutor` rather than written by the agent. With a borrowed provider session, it resolves the hook's model profile once, lazily, inside `invoke_agent()`: the `model_profile` the hook author passes (default `hook`); hooks that never call it build no model.

Agent-backed node hooks multiply model cost by the number of nodes they attach to. Prefer deterministic Python for node hooks unless semantic interpretation is genuinely required.

## Dynamic loading and imports

`HookExecutor` uses `importlib.util.spec_from_file_location()` to load the configured file from the audit snapshot. The file can live at any validated path inside the policy package because the loader opens that file directly.

The hook file does not receive an injected `executor` variable. `from executor.hook import GraphHook` uses Python's normal import system. The running application has already imported the project package, so `executor.hook` is available through the process's existing `sys.path` and `sys.modules`. The loader does not modify `sys.path`.

Hook files are loaded as standalone modules. Keep helper functions in the same file or import installed packages by absolute name. Package-relative imports such as `from .helpers import prepare_memory` are not supported.

## Execution order and firing rules

```text
pre_run
  pre_node(A) -> node A attempt 1..n -> post_node(A)
  pre_node(B) -> node B attempt 1..n -> post_node(B)
post_run
```

- `pre_run` completes before the first graph node. A failed pre-run prevents graph execution.
- `pre_node` runs once, immediately before a node's **first** attempt. It does not re-run for retries.
- `post_node` runs once, immediately after a node records a **completed** attempt and before routing advances. It does not run when a node ends failed, blocked, or needs-review.
- `post_run` runs after the graph reaches any terminal status. A failed post-run preserves the graph status but makes the command report the hook failure.

A failed node hook raises `HookError` out of the run, exactly like a failed graph hook.

Resume skips any hook slot that already completed and retries a failed one with the next attempt number. Because a failed `post_node` hook aborts the run after its node was already recorded, resume replays post-node hooks for every completed node entry before continuing; already-completed slots return immediately.

One `HookExecutor` instance owns all four phases for a workspace. It contains hook model configuration, dynamic class loading, attempt numbering, invocation, result application, and hook-history persistence. `ExecutionCoordinator` only calls `pre_run()`, `pre_node()`, `post_node()`, and `post_run()`.

## History

Each attempted hook produces one finalized history entry. Common identity and start-time fields are established before loading the hook class. A successful attempt applies the optional memory replacement before recording `status="completed"`. A failed attempt records `status="failed"`, a null result, and one retryable `hook_error`, then raises `HookError` to the coordinator. `agent_record` and `usage` remain null when the hook did not invoke its agent.

Hooks are node-like execution records but are not graph nodes. Their attempts are stored under `hook_entries` in the existing `node-history.json`:

```json
{
  "hook_entries": [
    {
      "phase": "pre_run",
      "node_id": null,
      "node_attempt": null,
      "hook_class": "hooks/runtime_hooks.py:PreRunHook",
      "attempt": 1,
      "status": "completed",
      "started_at": "2026-08-07T14:00:00Z",
      "completed_at": "2026-08-07T14:00:01Z",
      "result": {
        "summary": "Prepared execution memory.",
        "memory": "# Updated memory\n"
      },
      "agent_record": null,
      "usage": null,
      "errors": []
    },
    {
      "phase": "post_node",
      "node_id": "check_ei_cap",
      "node_attempt": 2,
      "hook_class": "hooks/ei.py:VerifyEiResult",
      "attempt": 1,
      "status": "completed",
      "started_at": "2026-08-07T14:03:00Z",
      "completed_at": "2026-08-07T14:03:00Z",
      "result": { "summary": "Verified check_ei_cap attempt 2." },
      "agent_record": null,
      "usage": null,
      "errors": []
    }
  ],
  "entries": []
}
```

`phase` identifies the lifecycle position. `node_id` is the target graph node for node hooks and `null` for graph hooks. `node_attempt` binds a `post_node` entry to the node attempt it reviewed and is `null` for graph hooks and `pre_node` hooks. `hook_class` is the audited class reference used for that attempt. Agent and usage records are null for deterministic hooks.

A hook slot is identified by `(phase, node_id)`. Attempts within a slot are contiguous from one and stop after the first completed attempt.

## Trust boundary

Dynamic imports execute trusted Python in the application process. A hook can access process credentials, write directly to the workspace, modify imported modules, block, or terminate the process. The `Hook` type contract does not provide isolation.

Use in-process hooks only for trusted, reviewed, short-running code. Untrusted hooks or enforceable timeouts require a subprocess or external worker and are outside this implementation.
