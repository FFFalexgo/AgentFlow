# Lifecycle hooks

Lifecycle hooks are human-authored code that runs immediately before or after a policy graph. They are configured in `overlay.json`, not in the AI-generated `graph.json`.

## Configuration

```json
{
  "hooks": {
    "pre_run": "hooks/runtime_hooks.py:PreRunHook",
    "post_run": "hooks/runtime_hooks.py:PostRunHook"
  }
}
```

The `hooks` object and both fields are optional. No other hook names or properties are allowed. Each value is a hook class reference in `<relative-python-file>:<class-name>` form. There is at most one class per phase.

The referenced file must be inside the policy package and must not be a symlink. The class must be a concrete subclass of `executor.hooks.Hook`.

Hook source files are copied into the execution workspace audit snapshot during initialization. Run and resume load the audited copy so later source changes cannot alter an existing execution.

## Adding a hook

1. Create a Python file inside the policy package, normally under `hooks/`.
2. Define one concrete `Hook` subclass for each configured lifecycle phase.
3. Implement `attempt()` and return `HookResult`.
4. Reference the class from `overlay.json` using `<relative-python-file>:<class-name>`.
5. Validate the policy package before running it.

Hook authors do not instantiate `Hook`, `HookExecutor`, or `NodeExecutor`. `HookExecutor` loads the configured class and constructs it when the corresponding lifecycle phase runs.

## Supported author API

The supported hook-authoring surface is intentionally small:

| API | Purpose |
| --- | --- |
| `attempt()` | Required method containing the hook behavior. It must return `HookResult`. |
| `invoke_agent(instruction, resources=(), include_request=False, tools=(), skills=())` | Optional helper that invokes one bounded Deep Agent and returns `HookResult`. It may be called once per attempt. |
| `self.workspace` | Live `ExecutionWorkspace` used by hook code. Use `list_resources()` and `read_resource()` for graph resources, or `list_request_documents()` and `read_request_document()` for request documents. |
| `self.node_id` | Lifecycle node ID: `pre_run` or `post_run`. |
| `self.attempt_number` | One-based attempt number for the current lifecycle phase. |
| `HookResult.summary` | Required summary of what the hook did. |
| `HookResult.memory` | Optional complete replacement for `memory.md`. |

Model objects, model IDs, harness profile keys, checkpointers, usage callbacks, and underscore-prefixed methods are executor-owned implementation details. Hook code must not depend on them.

### Supported hook behavior

A hook may:

- Read graph resources and request documents through the supported `self.workspace` methods when deterministic Python needs their content.
- Perform deterministic Python work.
- Call any number of ordinary helper functions defined in the same file or imported from installed packages.
- Call `invoke_agent()` once with exact graph resources, optional request access, resolved Python tools, and workspace skill names when model work is required.
- Return a memory replacement through `HookResult`.
- Raise an exception to fail the current hook attempt.

### Unsupported hook behavior

Hook authors should not:

- Override `Hook.__init__()`.
- Write `memory.md` or `node-history.json` directly.
- Change graph routing, attempt counters, or execution status.
- Construct or call `NodeExecutor` or `ExecutionCoordinator`.
- Call underscore-prefixed `Hook` or `HookExecutor` methods.
- Access executor-owned model, profile, checkpoint, or usage state.
- Invoke the hook agent more than once per attempt.
- Use absolute paths or parent traversal in attachment references.
- Perform work with side effects at module import time.

These restrictions define the supported contract, not a security boundary. Hook modules execute as trusted Python in the application process, so unsupported direct access remains technically possible and can break persistence or replay guarantees.

## Hook contract

The executor exposes two author-facing types:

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
```

`HookExecutor` constructs the hook and provides these attributes:

- `node_id`: `pre_run` or `post_run`, taken from the overlay key.
- `workspace`: the live `ExecutionWorkspace`.
- `attempt_number`: the current attempt number for this hook.

The hook returns a summary and may return a complete replacement for `memory.md`. `HookExecutor` validates the result, performs the memory write atomically, and records the result in `node-history.json`.

`memory=None` leaves `memory.md` unchanged. Any string value replaces the entire file; it is not a patch or append operation. To update one section, read the current memory, modify it, and return the complete resulting document. The hook author is responsible for preserving required memory structure and values.

## Deterministic example

```python
from executor.hooks import Hook, HookResult


class PreRunHook(Hook):
    def attempt(self) -> HookResult:
        memory = self.workspace.memory_path.read_text(encoding="utf-8")
        return HookResult(
            summary="Prepared execution memory.",
            memory=prepare_memory(memory),
        )


def prepare_memory(memory: str) -> str:
    return f"{memory.rstrip()}\n\n## Preparation\nReady.\n"
```

The overlay references `PreRunHook` directly. No separate `pre_run` function or alias is needed.

## Optional agent use

A hook may run deterministic Python only or call its provided Deep Agent once:

```python
from executor.hooks import Hook, HookResult


class PreRunHook(Hook):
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

The base `Hook` constructs this agent itself. It uses `HookResult` as the structured response and gives the model read-only access to permitted workspace and selected skill paths. Any memory replacement is returned to `HookExecutor` rather than written by the agent. The top-level provider in `config/agents.toml` selects the provider for both agents, `[agents.hook.models].<provider>` selects the hook model, and `[agents.hook.reasoning].<provider>` selects reasoning when supported. When the hook table is absent, the executor agent settings are reused.

## Dynamic loading and imports

`HookExecutor` uses `importlib.util.spec_from_file_location()` to load the configured file from the audit snapshot. The file can live at any validated path inside the policy package because the loader opens that file directly.

The hook file does not receive an injected `executor` variable. `from executor.hooks import Hook` uses Python's normal import system. The running application has already imported the project package, so `executor.hooks` is available through the process's existing `sys.path` and `sys.modules`. The loader does not modify `sys.path`.

Hook files are loaded as standalone modules. Keep helper functions in the same file or import installed packages by absolute name. Package-relative imports such as `from .helpers import prepare_memory` are not supported.

## Execution and history

`pre_run` completes before the first graph node. `post_run` runs after the graph reaches any terminal status. A failed pre-run prevents graph execution. A failed post-run preserves the graph status but makes the command report the hook failure. Resume skips a hook that already completed and retries a failed hook with the next attempt number.

One `HookExecutor` instance owns both phases for a workspace. It contains hook model configuration, dynamic class loading, attempt numbering, invocation, result application, and hook-history persistence. `ExecutionCoordinator` only calls `hook.pre_run()` and `hook.post_run()`.

Each attempted hook produces one finalized history entry. Common identity and start-time fields are established before loading the hook class. A successful attempt applies the optional memory replacement before recording `status="completed"`. A failed attempt records `status="failed"`, a null result, and one retryable `hook_error`, then raises `HookError` to the coordinator. `agent_record` and `usage` remain null when the hook did not invoke its agent.

Hooks are node-like execution records but are not graph nodes. Their attempts are stored under `hook_entries` in the existing `node-history.json`:

```json
{
  "hook_entries": [
    {
      "node_id": "pre_run",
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
    }
  ],
  "entries": []
}
```

There is no separate `phase` field because `node_id` already identifies the lifecycle position. `hook_class` is the audited class reference used for that attempt. Agent and usage records are null for deterministic hooks.

Agent-backed hooks store provider, model, and reasoning in `agent_record` and successful-call aggregates in `usage`. When detailed model-call recording is enabled for the execution, minimal hook call records are appended to `model-calls.jsonl` using the hook `node_id` and attempt; new hook-history entries do not embed `model_calls`.

## Trust boundary

Dynamic imports execute trusted Python in the application process. A hook can access process credentials, write directly to the workspace, modify imported modules, block, or terminate the process. The `Hook` type contract does not provide isolation.

Use in-process hooks only for trusted, reviewed, short-running code. Untrusted hooks or enforceable timeouts require a subprocess or external worker and are outside this implementation.
