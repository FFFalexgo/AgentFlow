# Evaluator data model

The shared boundary models are defined in [contracts.py](../../src/evaluator/contracts.py). They are Pydantic models with `frozen=True`: fields cannot be reassigned, but nested dictionaries are not deeply immutable. Status and terminal-reason fields are strings, not enums. The schemas do not validate benchmark-specific metadata or enforce cross-record identity.

## Agent-visible input

### RequestDocumentSpec

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | `str` | Supplied filename or attachment label. |
| `media_type` | `str` | MIME type used by the agent's document handling. |
| `content` | `bytes` | Original attachment bytes. |

All fields are required. This boundary model does not impose executor filename or size rules. AgentFlow applies executor `RequestDocument` and `RunRequest` validation during conversion; the baseline uses message content blocks and UTF-8 decoding for supported text types.

### AgentRequest

| Field | Type / default | Meaning |
| --- | --- | --- |
| `execution_id` | `str`, required and nonblank | Allocated once before preparation and preserved through report, score, and workspace. |
| `task_id` | `str`, required and nonblank | Stable source task identity supplied by the benchmark integration; no fallback. |
| `text` | `str = ""` | Initial visible task text. |
| `documents` | `tuple[RequestDocumentSpec, ...] = ()` | Optional visible attachments. |

Native expected answers, scoring criteria, and simulator instructions belong to the prepared case, not automatically to this request. Case tools are passed separately to `Agent.run`.

`PreparedCase(tools, *, text="", documents=())` stores only visible inputs and tools alongside benchmark-owned scoring state. It has no `AgentRequest`, execution ID, or workspace path. The evaluator constructs the request after preparation, validates its inputs, and supplies both identities. Invalid prepared inputs produce a preparation failure and the prepared case is still closed.

### EvaluatorTool and Tool

`EvaluatorTool` is a frozen dataclass; `Tool` is an alias for the same class.

| Field | Type / default | Meaning |
| --- | --- | --- |
| `name` | `str`, required | Nonblank tool name exposed to the model. |
| `description` | `str`, required | Model-visible description. |
| `func` | `Callable[..., Any]`, required | Case-owned implementation; must be callable. |
| `args_schema` | `type[BaseModel] \| None = None` | Optional explicit argument schema; otherwise inferred from the callable. |

`build_base_tools` rejects duplicate names within the supplied case tool list. It creates LangChain tools without copying the case state; calls reach the original callable and its owning case.

## Execution and scoring records

### AgentReport

| Field | Type / default | Meaning |
| --- | --- | --- |
| `execution_id` | `str`, required | Original request correlation key, also used by the benchmark result. |
| `status` | `str`, required | Agent execution status; exact `"failed"` bypasses normal benchmark scoring. |
| `output` | `str = ""` | Final textual answer, if returned. |
| `history` | `tuple[dict[str, Any], ...] = ()` | Inline serialized message history, used by the baseline. |
| `artifacts` | `Mapping[str, str] = {}` | Named paths to files/directories already created by the agent. |
| `diagnostics` | `Mapping[str, Any] = {}` | Execution diagnostics, including `phase` and `error` on caught failures. |

`read_output()` returns nonempty `output`; otherwise it reads the UTF-8 file at `artifacts["memory"]`. Missing memory or an `OSError` returns an empty string. This method does not derive a final answer from chat history.

The baseline returns LangChain `messages_to_dict` records: `type="human"` for the initial message, `type="ai"` with `data.tool_calls` for actions, and `type="tool"` with `data.tool_call_id` for results. Tool names, arguments, call IDs, and returned content remain available. Binary attachment blocks can make history large. A failed report can end with an AI tool call that has no result.

AgentFlow normally leaves inline history empty and returns `artifacts` keys `workspace`, `memory`, and `history`. The history path refers to executor node history, whose schema is different from the baseline's chat history. Artifact values are references, not attachment contents or copied files.

### BenchmarkResult

| Field | Type / default | Meaning |
| --- | --- | --- |
| `execution_id` | `str`, required | Case execution identity. |
| `native_ids` | `Mapping[str, Any] = {}` | Source index, trial, and benchmark-native identifiers. |
| `score` | `float`, required | Benchmark score; the model does not enforce a fixed range. |
| `score_components` | `Mapping[str, Any] = {}` | Benchmark-specific component values. |
| `terminal_reason` | `str = ""` | Benchmark stop reason or shared-loop error reason. |
| `diagnostics` | `Mapping[str, Any] = {}` | Scoring/failure/cleanup details. |

Shared-loop errors use score zero and `preparation_error`, `agent_error`, or `evaluation_error`. Cleanup normally augments the primary result. Automatically created failure results have no native IDs; the integration runner must supply them before persistence.

### BenchmarkRun

| Field | Type / default | Meaning |
| --- | --- | --- |
| `benchmark_results` | `tuple[BenchmarkResult, ...] = ()` | Scores in execution order. |
| `agent_reports` | `tuple[AgentReport, ...] = ()` | Reports in the same order. |

Records remain separate until saving. The writer pairs them with `zip(..., strict=True)` to reject different lengths; it does not validate matching run IDs. Providers and agents are responsible for preserving the request identity.

## Saved results

The writer requires `native_ids["index"]` to be a nonnegative integer; booleans are rejected. `native_ids["trial"]` defaults to zero and has the same constraints. The index comes from the source dataset or split selected by the integration, not from an execution counter. Native IDs such as `task_id` or `example_id` retain their own names and values.

If any result in the batch has a nonzero trial, every result in that batch uses a trial subdirectory. Otherwise paths omit the trial directory, including a batch containing only trial zero.

```text
output/
  task_2/result.json
  summary.json

output_with_trials/
  task_2/trial_0/result.json
  task_2/trial_1/result.json
  summary.json
```

| `result.json` field | Source |
| --- | --- |
| Caller provenance fields | Top-level expansion of the supplied mapping. |
| `index`, `trial`, `native_ids` | Benchmark native IDs; trial defaults to zero. |
| `execution_id` | Benchmark result. |
| `status` | Agent report. |
| `score`, `score_components`, `terminal_reason` | Benchmark result. |
| `output` | `report.read_output()`. |
| `history` | Inline report history, or parsed JSON at the history artifact path when inline history is empty. |
| `artifacts` | Agent report's path mapping. |
| `diagnostics.agent` | Agent report diagnostics. |
| `diagnostics.evaluation` | Benchmark result diagnostics. |

Provenance means caller-supplied experiment context such as benchmark, model, provider, agent architecture, and settings. The writer does not discover these values. Reserved result fields override provenance keys with the same name. All persisted values must be JSON serializable; bytes belong in input models, not arbitrary provenance or diagnostics.

`history` can be a list of chat records or an executor history JSON object when loaded from an artifact. It is not a standardized native benchmark trajectory. `summary.json` is a list of the result records with `history`, `output`, and `artifacts` removed, plus `result`, an absolute path to the corresponding result file. Summaries retain status, score, identity, provenance, and diagnostics.
