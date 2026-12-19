# AWS Bedrock provider

The AWS provider uses LangChain `ChatBedrockConverse` with one shared Boto3 Bedrock Runtime client. DeepAgents owns the agent loop, tools, skills, checkpoints, and structured output while Amazon Bedrock supplies each chat-model response through the Converse API.

## Credentials

The provider loads the ignored repository `.env` file without overriding environment variables already defined by the process. Boto3 then resolves credentials through its standard credential provider chain.

For access-key credentials, place these values in `.env`:

```dotenv
AWS_ACCESS_KEY_ID=your-access-key-id
AWS_SECRET_ACCESS_KEY=your-secret-access-key
AWS_SESSION_TOKEN=your-session-token
```

`AWS_SESSION_TOKEN` is required only for temporary credentials. Never put credentials in `config/aws.toml`, `config/agents.toml`, source files, or committed documentation.

You can use an AWS profile instead:

```dotenv
AWS_PROFILE=your-profile
```

Boto3 also supports IAM Identity Center, assume-role profiles, web identity, container credentials, and instance roles. See the [official Boto3 credential provider documentation](https://docs.aws.amazon.com/boto3/latest/guide/credentials.html).

The `credential_source` field in `config/aws.toml` is a diagnostic label. It does not change the Boto3 credential provider chain.

## Runtime configuration

Non-secret Bedrock client settings live in `config/aws.toml`:

```toml
[aws]
credential_source = ".env"
aws_default_region = "us-east-1"
bedrock_runtime_region = "us-east-1"
bedrock_runtime_endpoint_url = "https://bedrock-runtime.us-east-1.amazonaws.com"
connect_timeout = 10
read_timeout = 120
max_attempts = 3
retry_mode = "standard"
```

`bedrock_runtime_region` takes precedence over `aws_default_region`. The explicit endpoint is optional when the standard regional AWS endpoint is appropriate.

Add `aws_ca_bundle` only when the environment requires a custom corporate certificate authority bundle:

```toml
aws_ca_bundle = "C:/path/to/corp-ca-bundle.pem"
```

The path must exist on the machine running the executor. Remove the field to use Boto3's default certificate bundle. The checked-in configuration currently contains a workstation-specific CA-bundle path and must be changed or removed on other machines.

## Models and aliases

Each model in `config/agents.toml` has a `[models."<id>"]` table. The table key is a Bedrock model ID (a foundation-model or inference-profile ID accepted by the Converse API) or a SageMaker endpoint name. A table declares only its `provider` (`bedrock`, `sagemaker`, `codex`, or `openrouter`); every other key is sent to the model as an inference param, and omitted keys are not sent. An alias is a named variant under `[models."<id>".aliases.<alias>]` that overrides or `unset`s base keys:

```toml
[models."global.anthropic.claude-sonnet-5"]
provider = "bedrock"
reasoning_effort = "high"
max_tokens = 64000
thinking = { type = "adaptive" }

[models."global.anthropic.claude-sonnet-5".aliases.low_effort]
reasoning_effort = "low"

[models."gemma-vllm-endpoint-5f71aceb"]
provider = "sagemaker"
temperature = 0.0
```

Availability depends on the AWS account, Region, and model access.

### Reasoning params

`reasoning_effort` and `thinking` are not interchangeable. `langchain_aws` accepts `reasoning_effort` only for models whose profile declares `reasoning_effort_levels`, and an unlisted value raises `ValueError` while an unsupported model warns and ignores the key. The levels below are the complete set accepted by each model currently in `config/agents.toml`:

| Model | Accepted `reasoning_effort` | Mapped request field |
| --- | --- | --- |
| `global.anthropic.claude-sonnet-5` | `low`, `medium`, `high`, `xhigh`, `max` | `output_config.effort` (plus `thinking.type = "adaptive"`) |
| `global.anthropic.claude-haiku-4-5-20251001-v1:0` | none — warns and is ignored | — (set `thinking` explicitly) |
| `global.amazon.nova-2-lite-v1:0` | `low`, `medium`, `high` | `reasoningConfig.maxReasoningEffort` |
| `global.openai.gpt-5.6-luna` | `none`, `low`, `medium`, `high`, `xhigh`, `max` | `reasoning.effort` |

Omitting `reasoning_effort` on a model that supports it silently falls back to that model's default effort, so a Claude Sonnet 5 entry needs both keys: `thinking` enables extended thinking and `reasoning_effort` sets its effort.

### Thinking and forced tool choice

`create_bedrock_model` passes `thinking` through `additional_model_request_fields` at construction time, because `langchain_aws` resolves `supports_tool_choice_values` there and needs to know whether thinking is enabled. Setting it afterwards makes that resolution wrong.

This matters for structured output: `ToolStrategy` forces `tool_choice="any"`, and `Hook.invoke_base_model` forces a named tool. A thinking model whose entry sets `any_tool_choice_with_thinking = false` (the default) gets `auto` for either forced choice instead, chosen by `create_bedrock_model`, so `langchain_aws` never sees the forced choice and warns nothing. This does not rely on `langchain_aws`'s own model list, which does not cover Haiku 5.5: a named tool would otherwise reach Haiku 5.5 forced, and it silently drops thinking. Set the key to `true` only for a model that accepts a forced choice while thinking.

| Model | Forced `tool_choice` with thinking |
| --- | --- |
| `global.anthropic.claude-sonnet-5` | kept as `any` (`any_tool_choice_with_thinking = true`) |
| `global.anthropic.claude-haiku-4-5-20251001-v1:0` | sent as `auto` (`any_tool_choice_with_thinking = false`) |
| `global.anthropic.claude-haiku-5-5` | sent as `auto` (`any_tool_choice_with_thinking = false`) |
| `global.amazon.nova-2-lite-v1:0` | kept as `any` (uses `reasoningConfig`, not `thinking`) |
| `global.openai.gpt-5.6-luna` | kept as `any` (uses `reasoning`, not `thinking`) |

A downgraded model may answer in prose instead of calling the result tool, which
ends the agent loop with no structured output. Deep Agents node execution uses
`ToolControlMiddleware` to re-prompt it. Lifecycle hooks do not add that prose
nudge; a missing structured `HookResult` fails the hook attempt.


## Executor models

`ProviderSession` resolves each configured model alias to a scoped
model handle. For AWS entries, `bedrock` builds a `ChatBedrockConverse` and `sagemaker` builds a
`ChatSagemakerOpenAI`; runtime clients are shared only within the session.
The same facade also supports Codex and OpenRouter. A graph node selects a
model with the overlay `model_config` key (`{"model": "<id>", "alias": "<alias>"}`,
alias optional, inheriting the `agent` default's alias); nodes without it use the `agent` default from `[role_defaults]`, and
hooks use the `hook` default. Selections require a live provider session, while a caller may still inject a fixed raw
model. One graph run can mix providers across nodes. SageMaker publishes
available token/cache metrics in `response_metadata["model_usage"]`, including
final streaming usage. It preserves LangChain `usage_metadata` and omits
unreported model latency.


## Diagnostics

### SageMaker vision demo

The [vision demo](../../scripts/sagemaker_vision_demo.py) resolves a configured
SageMaker model through a provider session rather than constructing an adapter
or hardcoding an endpoint. Supply your image and a configured
SageMaker model:

```bash
PYTHONPATH=src .venv/bin/python scripts/sagemaker_vision_demo.py path/to/image.png \
  --provider-config config/agents.toml --model your-endpoint
```

`--alias` selects the configured alias of that model and is required, because the base
config is never used directly. Non-SageMaker selections fail before model/client construction. The
session remains open through invocation and closes on success or failure.
Running the demo sends image content to the configured endpoint and may be
billable; offline tests do not make that request.

### AWS permissions

The AWS identity must be authorized to invoke the configured model or inference
profile. Converse inference commonly requires `bedrock:InvokeModel`; streaming use
also requires the corresponding streaming permission. See the
[Boto3 Converse API reference](https://docs.aws.amazon.com/boto3/latest/reference/services/bedrock-runtime/client/converse.html).

## Data and cost boundary

AWS requests are networked and potentially billable. Prompts, tool schemas, tool results, and supported request-document content are sent to Amazon Bedrock and the selected model provider. AWS states that Bedrock does not store text, images, or documents supplied to the Converse operation and uses them only to generate the response; confirm applicable organizational, regional, and provider policies before processing sensitive material.
