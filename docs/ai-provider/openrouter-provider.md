# OpenRouter provider

The OpenRouter provider uses the dedicated LangChain `ChatOpenRouter` integration. DeepAgents continues to own the agent loop, tools, skills, checkpoints, and structured output while OpenRouter supplies each chat-model response.

## Authentication

Create an OpenRouter API key and place it in the ignored repository `.env` file:

```dotenv
OPENROUTER_API_KEY=your-key
```

An existing process environment variable takes precedence over `.env`. The `OPEN_ROUTER_APIKEY` name is also accepted; `OPENROUTER_API_KEY` takes precedence when both are set. Never put the key in `config/agents.toml` or commit the `.env` file.

## Configuration

Configure model entries under each profile, with an optional reasoning effort:

```toml
[agents.executor]
model = "deepseek/deepseek-v4-flash"
[agents.executor.models."deepseek/deepseek-v4-flash"]
provider = "openrouter"
reasoning_effort = "high"

[agents.hook]
model = "anthropic/claude-sonnet-5"
[agents.hook.models."anthropic/claude-sonnet-5"]
provider = "openrouter"
reasoning_effort = "high"

[agents.others]
model = "anthropic/claude-sonnet-5"
[agents.others.models."anthropic/claude-sonnet-5"]
provider = "openrouter"
reasoning_effort = "high"
```

Supported configured reasoning values are `none`, `minimal`, `low`, `medium`, `high`, `xhigh`, and `max`. Actual support depends on the selected model. Omit `reasoning_effort` to use the model or router default. In particular, dynamic routers such as `openrouter/auto` do not publish configurable reasoning efforts.

Use the centralized provider with the configured profiles above:

```python
from provider import ModelProvider, ModelSelection

provider = ModelProvider()
with provider.open() as session:
    agent_model = session.resolve(ModelSelection("executor"), scope="benchmark/agent").model
    customer_model = session.resolve(ModelSelection("others"), scope="benchmark/simulator").model
    judge_model = session.resolve(ModelSelection("others"), scope="benchmark/judge").model
    # Run model consumers inside this scope.
```

The evaluator owns role mapping and accepts configured model IDs through
`EvaluatorConfig.models`. Direct callers can supply a configured `model_id` in
`ModelSelection`. Independent scopes get separate models, retry budgets, and usage recorders. The provider session owns one SDK client per credential and API base URL. Synchronous and asynchronous callers share an HTTP connection pool on a dedicated Python `asyncio` event loop. The session closes both HTTP transports and stops the loop on exit. AgentFlow can borrow that session through
`provider_session=session`; both evaluator and executor use the same provider
infrastructure. There is no `evaluator.ModelProvider` API.

The package exports `create_openrouter_model(model_name, reasoning_effort=None)`, `BenchmarkChatOpenRouter`, and `OpenRouterConfigurationError`. Direct callers manage the returned model's SDK client lifetime themselves.

Responses provide normalized LangChain token/cache usage; terminal errors expose
the same provider-neutral metric names. Attempt/task aggregation belongs to the
consumer's callbacks, not the adapter. The unused `track_task()` and
`benchmark_task_metrics()` APIs have been removed. Node-scoped request retries
are unchanged. Request/retry wall time is not reported as inference latency;
consumer callbacks measure it separately as `call_latency_ms`.

## Data and cost boundary

OpenRouter requests are networked and potentially billable. Prompts, tool schemas, tool results, and supported request-document content are sent to OpenRouter and the upstream model provider selected for the request. Review the selected model and OpenRouter provider-routing and data policies before processing sensitive material.
