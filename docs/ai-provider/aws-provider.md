# AWS Bedrock provider

The AWS provider uses LangChain `ChatBedrockConverse` with one shared Boto3 Bedrock Runtime client. DeepAgents owns the agent loop, tools, skills, checkpoints, and structured output while Amazon Bedrock supplies each chat-model response through the Converse API.

## Credentials

The executor loads the ignored repository `.env` file without overriding environment variables already defined by the process. Boto3 then resolves credentials through its standard credential provider chain.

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

## Agent models

The global provider and per-agent Bedrock models are selected in `config/agents.toml`:

```toml
provider = "aws"

[agents.executor.models]
aws = "global.anthropic.claude-sonnet-5"

[agents.hook.models]
aws = "global.anthropic.claude-sonnet-5"
```

The values may be Bedrock foundation-model IDs or inference-profile IDs accepted by the Converse API. Availability depends on the AWS account, Region, and model access. The current configuration does not expose an AWS reasoning entry; Bedrock uses the selected model's configured or provider-default behavior.

Set the global provider to `aws` to use Bedrock for both agents, or pass `--provider aws` to `init`, `run`, or `resume` for one invocation.

## Executor model profiles

The executor CLI reads a per-agent catalog from `config/agents.toml`. Each entry declares a `provider` and its model identity, plus optional inference `params`:

```toml
[agents.executor]
provider = "bedrock"
model_id = "global.anthropic.claude-sonnet-5"

[agents.pii]
provider = "sagemaker"
endpoint_name = "qwen-vllm-endpoint-5f71aceb"
[agents.pii.params]
temperature = 0.0
```

`ModelResolver` resolves each entry to a concrete model: `bedrock` builds a `ChatBedrockConverse`, and `sagemaker` builds a `ChatSagemakerOpenAI` on the shared SageMaker Runtime client. A graph node selects a profile with the overlay `model_profile` key (for example `pii`); nodes without it use the `executor` profile, and hooks use the `hook` profile. One graph run can therefore mix Bedrock and SageMaker models across nodes. SageMaker usage metadata is not emitted, so `usage` is null for SageMaker nodes.


## Diagnostics

Construct the Bedrock Runtime client and print sanitized configuration without making a model request:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m executor aws-check
```

Make a live one-token Converse request with the configured executor model:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m executor aws-check --live
```

The live command is networked and potentially billable. The AWS identity must be authorized to invoke the configured model or inference profile. Converse inference commonly requires `bedrock:InvokeModel`; streaming use also requires the corresponding streaming permission. See the [Boto3 Converse API reference](https://docs.aws.amazon.com/boto3/latest/reference/services/bedrock-runtime/client/converse.html).

## Data and cost boundary

AWS requests are networked and potentially billable. Prompts, tool schemas, tool results, and supported request-document content are sent to Amazon Bedrock and the selected model provider. AWS states that Bedrock does not store text, images, or documents supplied to the Converse operation and uses them only to generate the response; confirm applicable organizational, regional, and provider policies before processing sensitive material.
