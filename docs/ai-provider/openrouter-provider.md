# OpenRouter provider

The OpenRouter provider uses the dedicated LangChain `ChatOpenRouter` integration. DeepAgents continues to own the agent loop, tools, skills, checkpoints, and structured output while OpenRouter supplies each chat-model response.

## Authentication

Create an OpenRouter API key and place it in the ignored repository `.env` file:

```dotenv
OPENROUTER_API_KEY=your-key
```

An existing process environment variable takes precedence over `.env`. The legacy `OPEN_ROUTER_APIKEY` name is also accepted; `OPENROUTER_API_KEY` takes precedence when both are set. Never put the key in `config/agents.toml` or commit the `.env` file.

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

The restored package also exports `create_openrouter_model(model_name, reasoning_effort=None)`, `BenchmarkChatOpenRouter`, and `OpenRouterConfigurationError`. The historical model retains `track_task()` and `benchmark_task_metrics()` for callers using task-scoped usage tracking. Direct callers manage the returned model's SDK client lifetime themselves.

## Data and cost boundary

OpenRouter requests are networked and potentially billable. Prompts, tool schemas, tool results, and supported request-document content are sent to OpenRouter and the upstream model provider selected for the request. Review the selected model and OpenRouter provider-routing and data policies before processing sensitive material.
