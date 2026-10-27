# Codex app-server provider

The Codex provider uses the official `openai-codex` Python SDK. The SDK starts a pinned Codex app-server runtime and communicates with it over JSON-RPC. It does not call `codex exec` and does not require an OpenAI Platform API key.

## Authentication

ChatGPT Pro can provide subscription-backed local Codex access. Authentication is stored by Codex and treated as a credential.

Check the current app-server account state:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m executor codex-check
```

If authentication is required, start device login and complete the displayed ChatGPT flow:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m executor codex-login
```

Do not commit or copy Codex authentication files. A ChatGPT subscription is appropriate for local user-driven runs. Use an OpenAI Platform API key or an approved enterprise access-token workflow for unattended CI or shared services.

## Running the executor

`config/agents.toml` selects one provider for the whole execution and records an explicit model for each agent and provider:

```toml
provider = "codex"

[agents.executor.models]
codex = "gpt-5.6-sol"
aws = "global.anthropic.claude-sonnet-5"
openrouter = "deepseek/deepseek-v4-flash"

[agents.executor.reasoning]
codex = "high"
openrouter = "high"

[agents.hook.models]
codex = "gpt-5.6-sol"
aws = "global.anthropic.claude-sonnet-5"
openrouter = "anthropic/claude-sonnet-5"

[agents.hook.reasoning]
codex = "high"
openrouter = "high"
```

Change the top-level `provider` to switch both agents. Change one model entry to give the executor and hook different models under the selected provider. Codex reasoning is configured independently for each agent with `none`, `low`, `medium`, `high`, `xhigh`, or `max`. The configured level is sent to app-server as `model_reasoning_effort` and persisted in the attempt's `agent_record`.

Initialize and run without a provider flag to use the configured defaults:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m executor init --policy-package fixtures\paystub\package
.\.venv\Scripts\python.exe -m executor run <workspace> --policy-package fixtures\paystub\package
```

Use `--provider aws`, `--provider codex`, or `--provider openrouter` on `init`, `run`, or `resume` to override the TOML for one invocation. Provider selection comes from configuration or the command override and is not persisted in the execution workspace.

## Trust boundary

`CodexAppServerChatModel` starts one reusable app-server process lazily. Each LangChain model call creates an ephemeral Codex thread in a temporary empty directory with read-only sandboxing, denied approvals, and web search disabled. The app-server receives serialized chat messages and tool schemas. Image blocks returned by bounded request-document tools are removed from the text envelope and sent as native app-server image inputs.

Codex returns one JSON-Schema-constrained assistant turn. Tool calls are returned to the existing Deep Agents loop for execution through its bounded tools and filesystem permissions. The app-server does not execute those tools itself.

Rejected responses raise `CodexProviderError` with returned token counts in `usage` and the SDK response ID in `provider_response_id`; either remains `None` when unavailable. JSON parsing errors include the reason and position without the raw response. Request loggers can include this usage in failed-request totals. The LLM-routing evaluator preserves these fields and the exception message in result diagnostics. This does not add retries or change node-history usage accounting.

## Limitations

- Codex app-server is adapted to a chat-model interface, so a graph node may consume several subscription-backed turns.
- Available models and rate limits follow the authenticated ChatGPT workspace and plan.
- This provider is intended for local execution and requires an authenticated Codex account.
