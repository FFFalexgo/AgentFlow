# OpenRouter provider

The OpenRouter provider uses the dedicated LangChain `ChatOpenRouter` integration. DeepAgents continues to own the agent loop, tools, skills, checkpoints, and structured output while OpenRouter supplies each chat-model response.

## Authentication

Create an OpenRouter API key and place it in the ignored repository `.env` file:

```dotenv
OPENROUTER_API_KEY=your-key
```

An existing process environment variable takes precedence over `.env`. Never put the key in `config/agents.toml` or commit the `.env` file.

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

The checked-in global provider remains `codex`. Set it to `openrouter` to switch both agents, or use `--provider openrouter` for one `init`, `run`, or `resume` invocation.

## Data and cost boundary

OpenRouter requests are networked and potentially billable. Prompts, tool schemas, tool results, and supported request-document content are sent to OpenRouter and the upstream model provider selected for the request. Review the selected model and OpenRouter provider-routing and data policies before processing sensitive material.
