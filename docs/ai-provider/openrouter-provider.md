# OpenRouter provider

The OpenRouter provider uses the dedicated LangChain `ChatOpenRouter` integration. DeepAgents continues to own the agent loop, tools, skills, checkpoints, and structured output while OpenRouter supplies each chat-model response.

## Authentication

Create an OpenRouter API key and place it in the ignored repository `.env` file:

```dotenv
OPENROUTER_API_KEY=your-key
```

An existing process environment variable takes precedence over `.env`. The `OPEN_ROUTER_APIKEY` name is also accepted; `OPENROUTER_API_KEY` takes precedence when both are set. Never put the key in `config/agents.toml` or commit the `.env` file.

## Configuration

Each agent has an OpenRouter model slug and may have an OpenRouter reasoning effort:

```toml
provider = "openrouter"

[agents.executor.models]
openrouter = "deepseek/deepseek-v4-flash"

[agents.executor.reasoning]
openrouter = "high"

[agents.hook.models]
openrouter = "anthropic/claude-sonnet-5"

[agents.hook.reasoning]
openrouter = "high"
```

Supported configured reasoning values are `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, and `max`. Actual support depends on the selected model. Omit the OpenRouter reasoning entry to use the model or router default. In particular, dynamic routers such as `openrouter/auto` do not publish configurable reasoning efforts.

The checked-in global provider remains `codex`. Select OpenRouter explicitly through the evaluator service, or set `provider = "openrouter"` for callers that use `ModelProvider()` without an explicit selection:

```python
from evaluator import ModelProvider

provider = ModelProvider("openrouter")
with provider.open() as models:
    agent_model = models["agent"]
    customer_model = models["simulator"]
    judge_model = models["judge"]
    # Run model consumers inside this scope.
```

All roles default to `agents.executor.models.openrouter`. Use `model_ids={"judge": "your-model-slug"}` for a role override. Reasoning uses `agents.executor.reasoning.openrouter`, or remains unspecified when omitted; `reasoning_effort` overrides it explicitly. Each role owns a separate SDK client managed by its synchronous context manager. Pass `provider.profile_key` to AgentFlow. This selection applies to the evaluator and experiment APIs; the executor CLI has its own model-construction path.

`google/gemma-4-26b-a4b-it` defaults to Google Vertex through OpenRouter, with `only = ["google-vertex/global"]` and `allow_fallbacks = false`. This default applies to both direct model construction and evaluator roles, and resolved provenance records it. Other models use OpenRouter default routing. An explicit provider mapping overrides the model default; an empty mapping opts into OpenRouter default routing. For example, `create_openrouter_model(model_name, provider={"only": ["Cloudflare"], "allow_fallbacks": False})` explicitly selects Cloudflare for any model. Tool schemas are forwarded without provider-specific schema rewriting. The [Smart Dispute benchmark configuration](../../benchmark/configs/smart_dispute.toml) keeps models, execution settings and `[openrouter."google/gemma-4-26b-a4b-it".provider]` together in one TOML. It selects AgentFlow with Gemma on Google Vertex and Sonnet 5 for the simulator. `provider_config` remains a file path: the CLI separates the OpenRouter table from evaluator settings and passes the same file path to the model loader. No additional provider file is needed. Routing follows the selected model, so any role using that Gemma model gets the same preferences; other models use default routing. The top-level `provider = "openrouter"` selects the service, while the nested `provider` table selects its hosting providers. AWS, SageMaker and Codex ignore the OpenRouter table. Resolved preferences are saved by role in benchmark provenance.

The package exports `create_openrouter_model(model_name, reasoning_effort=None, *, provider=None)`, `BenchmarkChatOpenRouter`, `OpenRouterConfigurationError`, and `OpenRouterRequestError`. `BenchmarkChatOpenRouter` provides `track_task()` and `benchmark_task_metrics()` for task-scoped usage tracking. Direct callers manage the returned model's SDK client lifetime themselves.

Within an AgentFlow node scope, `google/gemma-4-26b-a4b-it` routed exclusively to Cloudflare uses `tool_choice="auto"` in place of `"required"`. LangChain's `ToolStrategy` otherwise forces tool selection, which reproduced repeated successful lookups in a saved Smart Dispute node. The submission schema and structured-result validation remain active. Named tool choices and calls outside a node scope are unchanged. This compatibility adjustment does not establish that provider timeouts are resolved.

OpenRouter requests have a 240-second total deadline per attempt. Each node has two request retries shared across its model calls and ordinary node attempts. The counter belongs to the OpenRouter model and increments when the retry starts; it is not reconstructed from error history. The node scope is entered only for OpenRouter models. Counters last for the model instance's lifetime; recreating a model starts a new budget. Calls outside a node scope have two retries per model invocation. SDK retries are explicitly disabled.

Rate-limit failures (HTTP 429 or an embedded error code of 429) wait 60 seconds before each allowed retry. Other transient failures wait one second. Failure diagnostics record `retry_delay_seconds`, with zero when no retry will occur. This delay does not change the provider's quota.

Failed completions are rejected before tool execution. An exhausted or permanent request failure raises `OpenRouterRequestError` with `error_code="provider_failure"`, `retryable=False`, and sanitized diagnostics from the failed request attempts in its message. The existing node failure recorder saves that message once in `node-history.json`, with code `provider_failure` and status `needs_review`. The executor recognizes the error category without importing OpenRouter; the evaluator prevents whole-case retries after provider recovery is exhausted. Recovered requests use the existing application logger and do not create node errors or another log file. Existing token metrics cover accepted completions; returned usage for failed attempts is included in the diagnostics when available.

## Data and cost boundary

OpenRouter requests are networked and potentially billable. Prompts, tool schemas, tool results, and supported request-document content are sent to OpenRouter and the upstream model provider selected for the request. Review the selected model and OpenRouter provider-routing and data policies before processing sensitive material.
