# AI provider documentation

| Provider | Documentation |
| --- | --- |
| AWS Bedrock | [Credentials, regional settings, model selection, and trust boundary](aws-provider.md) |
| Codex app-server | [Authentication, configuration, trust boundary, and limitations](codex-provider.md) |
| OpenRouter | [API-key authentication, model selection, reasoning, data, and cost](openrouter-provider.md) |

The top-level `provider` API exposes the model service/session, model contracts, usage types, and shared errors. Specialist utilities stay in their modules: import `FrozenJSONValue` or `validate_model_parameters` from `provider.contracts`, not from `provider`.

## Scoped, on-demand models

`provider.ModelProvider` reads an immutable model snapshot from `config/agents.toml`. A model's settings are layered, and each layer overrides the one before it:

1. `[models."<id>"]`: the model's base provider and inference parameters, defined once.
2. `[agents.<profile>.models."<id>"]`: a profile offers the model. An empty table inherits the base; keys replace base settings, and `unset = ["key", ...]` removes inherited ones (naming a key the base lacks is an error). The provider cannot change. An entry with no matching `[models]` table must be complete, as before.
3. `model_overrides` in a benchmark/evaluator config (see [evaluator settings](../evaluator/instructions.md#settings)), per role, with the same keys and `unset`. It applies to that run only and never edits the file.

The table key is also the SageMaker endpoint identity. A profile's `model` is its default, not a mutable active model. From Python, `ModelProvider(model_params_overrides={profile: {model_id: {...}}})` applies layer 3 to a loaded snapshot; unknown profiles or models, and settings the provider rejects, raise `ProviderConfigurationError`.

For example, one profile can contain both providers, and the hook can differ from the executor on the same model:

```toml
[models."global.amazon.nova-2-lite-v1:0"]
provider = "bedrock"
max_tokens = 4096
reasoning_effort = "low"

[models."gemma-vllm-endpoint"]
provider = "sagemaker"
max_tokens = 1024

[agents.executor]
model = "global.amazon.nova-2-lite-v1:0"
[agents.executor.models."global.amazon.nova-2-lite-v1:0"]
[agents.executor.models."gemma-vllm-endpoint"]

[agents.hook]
model = "global.amazon.nova-2-lite-v1:0"
[agents.hook.models."global.amazon.nova-2-lite-v1:0"]
unset = ["reasoning_effort"]
```

Resolve configured defaults or overrides at any point in an open session:

```python
from provider import ModelProvider, ModelSelection

provider = ModelProvider()
review_selection = ModelSelection("executor")
extract_selection = ModelSelection("executor", "gemma-vllm-endpoint")
provider.validate([review_selection, extract_selection])

with provider.open() as session:
    review = session.resolve(review_selection, scope="flow-1/review/attempt-1")
    extract = session.resolve(extract_selection, scope="flow-1/extract/attempt-1")
    review_result = review.model.invoke("Review the supplied evidence.")
    extract_result = extract.model.invoke("Extract the supplied fields.")
    metadata = review.metadata.model_dump(mode="json")
    usage = review.usage
    session_usage = session.usage
```

Use an actually configured endpoint; the example does not provision one. Validation and empty sessions create no transport clients and import no optional provider SDKs. `.env` defaults load once when constructing the service, without overriding existing environment values. AWS connection settings and OpenRouter credentials load only when their provider is selected. OpenRouter and Codex require their respective optional dependencies.

Handles are cached by `(scope, profile or None, provider, model ID)`. An omitted model ID and its explicit default share a handle in the same scope. Another model, profile, provider, or scope gets a separate model instance. Reusing a key with different parameters raises `ProviderConfigurationError`. Within one session, Bedrock and SageMaker share their respective runtime clients, Codex reuses idle processes for matching model settings, and OpenRouter shares its SDK client and HTTP connections across scopes using the same credential and API base URL. Independent scopes may invoke concurrently. Callers serialize calls within a conversation scope and own routing policy.

## Programmatic configuration

TOML stays the default (`ModelProvider()`). Models can also come from Python without TOML model entries:

```python
from provider import ModelProfile, ModelProvider, ModelSelection, ModelSpec

spec = ModelSpec(provider="bedrock", model_id="supported-model-id", parameters={"max_tokens": 1024})

# Explicit spec: no profile, no TOML.
with ModelProvider(config_path=None).open() as session:
    handle = session.resolve(spec, scope="standalone/review/attempt/1")

# Whole flow in Python: profiles replace the TOML file.
profiles = {"executor": ModelProfile("m", {"m": spec}), "hook": ModelProfile("m", {"m": spec})}
with ModelProvider(config_path=None, profiles=profiles).open() as session:
    handle = session.resolve(ModelSelection("executor"), scope="run/node/a/attempt/1")
```

`profiles` requires `config_path=None`. A spec is used as given, never merged with a configured entry, and its handle has `profile=None`. An unknown `ModelSelection` is an error, not an implicit spec. Parameter validation is the same for TOML, Python profiles, and specs, and `validate()` and `describe()` accept specs without creating clients. Naming a model ID does not make it available on a provider. The provider accepts no caller-built `BaseChatModel`; tests stub provider construction instead.

`scope` is the caller-defined **model-instance key**, not another ownership layer or an authorization scope. `NodeExecutor` supplies an execution/node/attempt key, hooks supply an execution/hook/attempt key, and evaluator conversations supply their case/conversation identity. For example, `run/node/review/attempt/1` and `run/node/review/attempt/2` create separate instances and telemetry even when both select the same configured model. Reusing the same key and selection returns the same instance and continues its accounting. The provider does not parse the key or decide node/attempt boundaries.

Every handle automatically attaches its own model-call recorder, preserving existing model callbacks. Calls through the model, bound tools, agents, and sync/async streams are recorded without passing another usage callback. `handle.metadata` is the frozen `ModelMetadata` pydantic model (serialize with `model_dump(mode="json")`); `handle.usage` returns detached aggregate usage, or `None` until the first call finishes. `handle.telemetry` is the already-attached live recorder. Consumers that need ongoing accounting can retain that reference instead of keeping both a handle and a separate recorder; they must not register it again.

`session.usage` returns `UsageTotals` summed over every handle in the open session, or `None` until some handle's first call finishes. It sums the existing token/cache/latency fields, not cost or elapsed session time. Handles in different scopes, nodes, or profiles all contribute; independent sessions remain separate. Repeated resolution of the same handle does not attach another recorder. Handles are sampled individually, not as one atomic execution transaction.

Read `session.usage` before closing the session; reading it from a closed session raises `ProviderUnavailableError`. The session stores aggregates, not prompts, tool results, individual request records, or crash-durable execution history.

The session closes its resources once, including after initialization or request failures. Finish/join all model consumers and consume or close streams **before** leaving the context. Context exit does not cancel tasks, and handles must not escape it. Resolving after closure raises `ProviderUnavailableError`.

## Errors and compatibility

Catch public `ProviderError` subclasses rather than SDK exceptions: `ProviderConfigurationError` for invalid configuration/selections, `ProviderUnavailableError` for missing extras, credentials, or initialization failure, and `ProviderInvocationError` for terminal requests/stream failures. Errors preserve their cause, safe attribution, retryability, allowlisted diagnostics, and available usage/response IDs. Caller, tool, and output-validation bugs are not broadly reclassified as SDK failures. There is no automatic cross-provider fallback or replay of a failed stream.

`error.usage` is a JSON-serializable detached copy of validated numeric values. Codex error usage includes flat `cache_read_tokens`; successful LangChain messages retain their existing nested usage metadata. `CodexProviderError` remains the invocation-error subtype, with `provider_response_id` as a read/write compatibility alias for `response_id`. Codex initialization/authentication failures now use `ProviderUnavailableError`; request deadlines use `CodexProviderError`. Legacy adapter construction helpers and raw fixed-model injection remain available for compatibility. Configured models resolve through `ProviderSession`; node `model_profile` overrides require a live session. Legacy helpers still perform their own settings/environment discovery when no explicit client or credentials are supplied. Existing OpenRouter request retries remain unchanged; benchmark aggregation belongs to consumer callbacks, not adapters.

## Consumer ownership

The executor CLI opens one `provider.ModelProvider` session around execution or resume and checkpoint lifetime. Evaluator task attempts open independent sessions through scoring; AgentFlow passes the session to nodes and hooks. Node `model_profile` overrides resolve within that attempt's scope. Hooks use their own selection and model identity.

AgentFlow exposes no `model_id`, `hook_model_id`, or raw model arguments; node and hook identities come from provider handles. `AgentFlow.aclose()` and async context exit do not close the borrowed session. The evaluator uses `provider.ModelProvider` directly; role mapping, model overrides, and role provenance belong to `Evaluator`. Before the run, it builds every selected role model once, so a model that cannot be built stops the run before any job starts.

`provider.profiles` lists configured names, and `provider.describe(selection)` returns safe metadata without creating a model or client. For Bedrock and SageMaker it reads non-secret AWS settings to report the effective region, but does not discover credentials.

## Fixed model per agent invocation

Pass an open provider session to `AgentFlow`, `BaselineDeepAgent`, `LLMRoutingAgent`, or the executor runtime. Models come from the TOML `executor` and `hook` profile defaults; these consumers expose no `selection` or `hook_selection` arguments. A hook author chooses the profile for each hook agent with `invoke_agent(..., model_profile=...)` (default `"hook"`); nothing hook-wide is set on `AgentFlow` or `create_coordinator`. The evaluator sets the `hook` profile's default to the executor's model unless `models.hook` is set.

Evaluator `models.agent` and `models.hook` overrides are applied once to the provider's immutable configuration snapshot. They do not modify the TOML file or another provider's defaults. Simulator/judge role mapping stays in evaluator.

A node resolves its model once per attempt, in the coordinator; a hook resolves once, lazily, when it calls `invoke_agent()`; baseline and LLM-routing resolve once per case run. A node's configured `model_profile` chooses another profile's configured default for that node. Different nodes, hooks, cases, and independent agents may use different configured models.

For example, with the two executor candidates configured above:

```python
from evaluator import AgentFlow
from provider import ModelProvider

provider = ModelProvider(model_params_defaults={"executor": "gemma-vllm-endpoint"})
with provider.open() as session:
    flow = AgentFlow(
        graph,
        provider_session=session,
    )
    report = await flow.run(request, tools)
```

All tool turns, ToolControl nudges, structured-output retries, and transport retries keep the invocation's selected model. There is no selection middleware, selector callback, model proxy, or within-agent model switching. The agent's tools, output strategy, and harness are constructed for that fixed model. Conflicting caller harness registrations fail explicitly. There is no automatic provider fallback or stream replay.

Deep Agents identity lookup, harness settings, and registration belong to `executor.agent.deepagent.harness`. Provider exposes models and generic metadata, not harness helpers, and does not import executor or Deep Agents.

Histories written as schema `1.4.0` keep one `agent_record` per attempt: the handle's `ModelMetadata` (`model_id`, provider, safe parameters, and profile/region when known). Usage totals and optional full trajectories remain in their existing fields. There is no parallel request hierarchy, generated model-call ID, model summary, or configuration-change log. Tool-call IDs still pair tools with their results. Resume uses finalized history and existing agent checkpoints, not a separate recovery journal. Checkpointed node attempts without finalized history are recorded as interrupted, then follow their retry/failure policy. Model attribution and aggregate usage not finalized before process interruption are not recovered. Future attempts use current selections; completed entries remain unchanged. Retries may repeat tool actions; this is not exactly-once execution. AgentFlow reports refer to workspace history; standalone baseline/routing reports carry one model record and usage total. With trajectories disabled, history retains attempt attribution rather than a request-by-request audit. See the [history contract](../../schema/NODE_HISTORY_SCHEMA.md).

### Usage ownership

Provider adapters publish the exported `ModelUsage` typed record in `message.response_metadata["model_usage"]`. It contains available `input_tokens`, `output_tokens`, `total_tokens`, `cache_read_tokens`, `cache_write_tokens`, `model_latency_ms`, and optional `cost`. `ProviderError.usage` uses the same type. Providers normalize and validate these records; consumers read them directly. The normalization helper is private to the provider package.

LangChain `usage_metadata` remains unchanged for streaming accumulation, DeepAgents, and LangSmith. It retains cache TTL details; the canonical record sums generic, five-minute, and one-hour cache writes. Streaming publishes one canonical record on one chunk per call, avoiding additive metadata duplication. Bedrock normalizes its scalar/list millisecond metrics; Codex exposes its reported duration. SageMaker requests final streaming usage and preserves OpenAI-style cache details. Unknown inference latency is omitted, not replaced with request wall time, including on OpenRouter.

`provider.telemetry` owns the shared `UsageTotals` and `ModelUsageRecorder` types. Consumers read their resolved handle's `metadata` and `usage`; the handle installs its own recorder, so consumers never construct or attach one. The recorder aggregates metrics over its handle's lifetime, and measures `call_latency_ms` in memory without writing files. Completed calls retain caller timing even when no usage was reported. Trajectories read the same usage record; neither consumer converts or validates provider usage.

Baseline attribution uses the resolved handle's metadata; its constructor has no `model_id` or raw model argument. Callers choose opaque scopes that identify their node attempts, hooks, cases, or conversations; the provider never interprets those roles. Session-backed consumers must not attach a second usage recorder for the same accounting. Executor history and per-turn trajectories remain executor responsibilities.

Saved history fields remain unchanged: aggregate totals omit `total_tokens` and `cost`, per-turn history includes `total_tokens`, and both retain a single `cache_write_tokens` total. Unreported numeric history categories remain zero. Existing finalized histories are not rewritten. Rebuilding trajectories from older raw messages does not fall back to `usage_metadata` when `model_usage` is absent. There is no provider-owned benchmark task tracker or parallel request-record history.

Session-backed `ModelConversation` instances resolve an explicit selection and scope once, bind permitted tools once, and aggregate usage through all delivered turns. Tau2 and Smart Dispute resolve their simulators from the live session through the `provider_session` and `model_selections` stored on the `Benchmark` base class; each simulator trial has its own scope. Tau2 resolves judges per scoring call and separately for preflight, retaining their model record and usage in benchmark diagnostics. Extraction hooks use the hook attempt's configured model and existing history fields, including retries and failures.

No within-conversation model switching or extra request-history contract is added.
