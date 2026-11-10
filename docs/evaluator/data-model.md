# Evaluator data model

The shared boundary models are defined in [contracts.py](../../src/evaluator/contracts.py). They are Pydantic models with `frozen=True`: fields cannot be reassigned, but nested dictionaries are not deeply immutable. Status and terminal-reason fields are strings, not enums. The schemas do not validate benchmark-specific metadata or enforce cross-record identity.

## Optional interaction records

[tools.py](../../src/evaluator/tools.py) provides records for cases that use shared tool execution and model conversations. These do not add fields to `AgentRequest`, `AgentReport`, or `BenchmarkResult`, and benchmarks can keep native evidence formats instead.

| Record | Fields and rules |
| --- | --- |
| `ToolCallRecord` | Nonempty `id`, `name`, and `requestor`; JSON `arguments`. IDs are unique within each caller role. |
| `TrajectoryMessage` | Nonempty `role`, optional text `content`, ordered `tool_calls`, and result-only `id`, `requestor`, and `error` fields. Only the `tool` role is reserved. A call's requestor must match its message role. A result requires text and call identity. |

Both are strict, frozen Pydantic models that reject extra fields. Nested argument dictionaries are not deeply immutable; `ToolSession` copies incoming records and serializes results as they occur so later tool mutations cannot change retained evidence. It permits arbitrary caller-defined speaker roles. `validate_trajectory` checks call/result pairing when complete evidence is required; unexpected failures can leave unfinished batches for diagnostics. The benchmark selects and serializes its transcript when producing results. Model system prompts are kept in conversation context and are not automatically included in the transcript.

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
| `text` | `str = ""` | Brief task instructions, without domain policy. `messages()` places it before selected dialogue; AgentFlow also copies it into the executor request record. |
| `documents` | `tuple[RequestDocumentSpec, ...] = ()` | Optional visible attachments. |
| `conversation` | `Callable[[], Sequence[ConversationMessage]] \| None = None` | Optional read-only live public dialogue source; excluded from serialization and repr. |

`ConversationMessage` is a strict frozen model with `role: Literal["user", "assistant"]` and `content: str`; additional fields are rejected. It carries delivered speech, with no tool-call, system-prompt, or native state fields. The benchmark maps its native speaker names to these agent-facing roles.

`AgentRequest.messages(mode="full")` reads and validates that source on every call, prepends static `text` when present, and returns plain role/content dictionaries. `full` includes all public dialogue; `latest` includes only its most recent user message, or none if there is no user message yet. Selection leaves the source untouched. The callback must remain valid throughout agent execution, have no side effects, and return only public dialogue; it cannot be restored from a serialized request.

Native expected answers, scoring criteria, and simulator instructions belong to the prepared case, not automatically to this request. Case tools are passed separately to `Agent.run`.

AgentFlow's policy instructions come from graph/node prompts; a baseline's policy belongs in its configured `system_prompt`. `AgentRequest` serves every evaluator agent. `RunRequest` is a separate executor type for workspace initialization and attachment retention. Its `text` is persisted rather than automatically added to model context. AgentFlow's evaluator-owned node subclass separately supplies `request.messages(conversation_mode)` at each attempt. For dialogue-only requests, an initial public-dialogue rendering satisfies the executor's text-or-documents requirement without creating an attachment or changing the original request.

`PreparedCase(tools, *, text="", documents=())` stores visible inputs and tools alongside benchmark-owned scoring state. It has no `AgentRequest`, execution ID, or workspace path. The loop takes ownership after preparation returns, calls optional `open()`, and then constructs the request. Opening or input-validation failure produces a preparation failure; the case is finalized and closed. Optional `Benchmark.native_ids(case)` supplies JSON metadata before preparation. It defaults to an empty mapping and does not change agent-visible inputs.

Optional `PreparedCase.conversation()` defaults to an empty sequence. Conversational integrations return a projection of their existing transcript, including opening/prefill and subsequently delivered exchanges. The loop passes the bound method to `AgentRequest`; it does not copy private state or create a second conversation store. Ordinary callback/validation failures during agent execution follow the existing agent failure path.

### EvaluatorTool and Tool

`EvaluatorTool` is a frozen dataclass; `Tool` is an alias for the same class.

| Field | Type / default | Meaning |
| --- | --- | --- |
| `name` | `str`, required | Nonblank tool name exposed to the model. |
| `description` | `str`, required | Model-visible description. |
| `func` | `Callable[..., Any]`, required | Case-owned implementation; must be callable. |
| `args_schema` | `type[BaseModel] \| None = None` | Optional explicit argument schema; otherwise inferred from the callable. |

`index_tools(tools)` returns an ordinary name-to-`EvaluatorTool` dictionary in input order, rejecting duplicate names and non-tool entries. Values are the original objects, so lookup preserves the bound callable and its case. Indices belong to their callers; identical names in different cases or roles are independent. Missing-name lookup raises `KeyError`; there is no global registry or source-path loading.

`PreparedCase` uses this validation and stores its exposed tools as a tuple. Editing the caller's original list cannot alter that tuple. The existing `Agent.run(request, tools)` contract still receives a sequence. `build_base_tools` uses the same indexing check for direct agent callers, then converts to LangChain tools without copying case state. The index and conversion do not execute tools, serialize results, or record benchmark events; those remain the case's responsibility.

## Execution and scoring records

### AgentReport

| Field | Type / default | Meaning |
| --- | --- | --- |
| `execution_id` | `str`, required | Original request correlation key, also used by the benchmark result. |
| `status` | `str`, required | Agent execution status; exact `"failed"` bypasses normal benchmark scoring. |
| `output` | `str = ""` | Final textual answer, if returned. |
| `history` | `tuple[dict[str, Any], ...] = ()` | Inline serialized message history, used by the baseline. |
| `artifacts` | `Mapping[str, str] = {}` | Named paths to files/directories already created by the agent. |
| `diagnostics` | `Mapping[str, Any] = {}` | Execution diagnostics; bridge/baseline caught failures use `phase` and `exception_type`. |
| `agent_record` | `provider.ModelMetadata \| None = None` | Standalone baseline/routing model attribution: `model_id`, provider, parameters, and profile/region when known. |
| `usage` | `dict[str, int] \| None = None` | Standalone aggregate token counts and latency. |

`read_output()` returns nonempty `output`; otherwise it reads the UTF-8 file at `artifacts["memory"]`. Missing memory or an `OSError` returns an empty string. This method does not derive a final answer from chat history.

`read_scoring_response()` returns nonempty `output` or the last completed history entry's result summary, with no memory fallback. No declared history or no matching result yields an empty string; declared history read/parse errors propagate. `read_tool_calls()` reads inline messages followed by any declared AgentFlow history/audit files and returns existing valid and invalid call dictionaries in order, including repeats and malformed argument text. A nonempty trace without calls yields `[]`; absent history or unreadable declared records raises. Both methods only read existing data. They do not populate `output`, change serialized fields, establish delivered dialogue, or establish that a tool operation succeeded.

The baseline returns LangChain `messages_to_dict` records: `type="human"` for the initial message, `type="ai"` with `data.tool_calls` for actions, and `type="tool"` with `data.tool_call_id` for results. Tool names, arguments, call IDs, and returned content remain available. Binary attachment blocks can make history large. A failed report can end with an AI tool call that has no result.

AgentFlow normally leaves inline history empty and returns `artifacts` keys `workspace`, `memory`, and `history`. The history path refers to executor node history, whose schema is different from the baseline's chat history. Artifact values are references, not attachment contents or copied files.

AgentFlow keeps per-node and per-hook model records and usage in that workspace history, not duplicated in report-level records. Standalone baseline and LLM-routing agents retain one selected model throughout the run and expose its record and aggregate usage directly. Results serialize these fields alongside existing histories; there is no parallel model-request hierarchy, persisted model summary, or configuration-change log.

### BenchmarkResult

| Field | Type / default | Meaning |
| --- | --- | --- |
| `execution_id` | `str`, required | Case execution identity. |
| `native_ids` | `Mapping[str, Any] = {}` | Source index, trial, and benchmark-native identifiers. |
| `score` | `float`, required | Benchmark score; the model does not enforce a fixed range. |
| `score_components` | `Mapping[str, Any] = {}` | Benchmark-specific component values. |
| `terminal_reason` | `str = ""` | Benchmark stop reason or shared-loop error reason. |
| `diagnostics` | `Mapping[str, Any] = {}` | Scoring/failure/cleanup details. |

Shared-loop errors use score zero and `preparation_error`, `agent_error`, or `evaluation_error`. All results retain the task ID and optional native identifiers captured before preparation. `Benchmark.finalize_result(case, prepared, result)` can attach diagnostics before cleanup; its default is a no-op. Finalization and cleanup failures add secondary diagnostics without replacing the primary outcome. No integration-side identity repair is needed.

### BenchmarkRun

| Field | Type / default | Meaning |
| --- | --- | --- |
| `benchmark_results` | `tuple[BenchmarkResult, ...] = ()` | Scores in execution order. |
| `agent_reports` | `tuple[AgentReport, ...] = ()` | Reports in the same order. |

Records remain separate until saving. The writer pairs them with `zip(..., strict=True)` to reject different lengths and checks that paired execution IDs match before writing the record.

## Saved results

The writer does not require an index. A supplied non-null `native_ids["index"]` must be a nonnegative integer; booleans are rejected. With an index, `native_ids["trial"]` defaults to zero and must also be a nonnegative integer. These optional numeric fields select `task_<index>` and trial directories. Other native IDs such as `suite` or `example_id` retain their own names and values.

If an indexed result in the batch has a nonzero trial, indexed results use trial subdirectories. Otherwise indexed paths omit that directory. Results without an index always use `execution_<escaped execution_id>/result.json`, with null `index` and null `trial` when absent. The execution ID is reversibly percent-escaped, including periods, so it cannot introduce path separators or traversal; the prefix avoids reserved device names on Windows. This supports benchmarks with string identifiers without assigning synthetic source indices.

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
| `index`, `trial`, `native_ids` | Benchmark native IDs; missing index is null, and missing trial defaults to zero only for indexed records. |
| `execution_id` | Benchmark result. |
| `status` | Agent report. |
| `score`, `score_components`, `terminal_reason` | Benchmark result. |
| `output` | `report.read_output()`. |
| `history` | Inline report history, or parsed JSON at the history artifact path when inline history is empty. |
| `artifacts` | Agent report's path mapping. |
| `diagnostics.agent` | Agent report diagnostics. |
| `diagnostics.evaluation` | Benchmark result diagnostics. |

Tau2 and Smart Dispute resolve their simulators from the borrowed provider session, one scope per trial. Each simulator's `ModelMetadata` (`agent_record`) and aggregate `usage` (`provider.telemetry.UsageTotals`) are stored in `diagnostics.evaluation.simulator`. Tau2 scoring stores the judge's record under `diagnostics.evaluation.judge`. Simulator and judge usage is kept separate from the agent's total.

Tau2's `judge_probe.json` records `valid_response`, `outcomes`, `agent_record` and `usage` for the preflight judge call, including an invalid response before the error propagates. Probe usage does not enter task scoring.

Provenance means caller-supplied experiment context such as benchmark, model, provider, agent architecture, and settings. The writer does not discover these values. Reserved result fields override provenance keys with the same name. All persisted values must be JSON serializable; bytes belong in input models, not arbitrary provenance or diagnostics.

`history` can be a list of chat records or an executor history JSON object when loaded from an artifact. It is not a standardized native benchmark trajectory. `summary.json` is a list of the result records with `history`, `output`, and `artifacts` removed, plus `result`, an absolute path to the corresponding result file. Summaries retain status, score, identity, provenance, and diagnostics.
