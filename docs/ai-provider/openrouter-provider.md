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

Agent runs use OpenRouter's native JSON-schema response format. Structured
results are returned as constrained JSON text and are not exposed to the model
as response tools. Ordinary business tools remain available and strict in the
same request. Missing customer input is represented within the single result
schema rather than through a separate response tool.

OpenRouter tool definitions are strict by default. The client sends the
Anthropic structured-output beta header required by OpenRouter and marks each
function schema `strict: true`. The native response schema is also marked
strict. Before binding, the client removes JSON Schema keywords that Anthropic
grammars do not support and closes object schemas with
`additionalProperties: false`. The runtime still applies the complete Pydantic
and overlay schema after constrained decoding. New or changed strict schemas
can have noticeable first-request compilation latency before the provider
cache is warm.

The `openrouter-haiku` compatibility profile uses a structured-output tool.
For `google/gemma-4-31b-it` only, the executor also accepts a final JSON
object returned as plain text or in an initial `json` code fence when the model
skips that tool. Any prose after the complete code fence is ignored. The usual
node schema and successful business-tool checks still apply. Other models and
the native `openrouter` profile are unchanged.

For `deepseek/deepseek-v4-flash`, the OpenRouter client also repairs the
observed malformed empty arguments on zero-argument tool calls. Other invalid
tool calls are left unchanged and still fail validation.

The checked-in global provider remains `codex`. Set it to `openrouter` to switch both agents, or use `--provider openrouter` for one `init`, `run`, or `resume` invocation.

## Data and cost boundary

OpenRouter requests are networked and potentially billable. Prompts, tool schemas, tool results, and supported request-document content are sent to OpenRouter and the upstream model provider selected for the request. Review the selected model and OpenRouter provider-routing and data policies before processing sensitive material.
