# AWS Bedrock Executor Integration Plan

## Purpose

Integrate AWS Bedrock with the existing typed-graph executor without creating a second execution path or a model-selection framework.

## Current architecture

- `config/aws.toml` contains non-secret AWS settings.
- The ignored project `.env` supplies temporary credentials through boto3's standard environment provider.
- `config/agents.toml` is the only model configuration. Each agent has one Bedrock `model_id`.
- `src/aws` owns shared AWS settings and Bedrock Runtime client construction.
- `ExecutionCoordinator` constructs `ChatBedrockConverse` and passes the model directly to `NodeExecutor`.
- The CLI instantiates graph, workspace, coordinator, AWS settings, and runtime-client objects directly.
- AWS tests live under `tests/aws`.

Model construction is direct and has no intermediate selection layer.

## Delivery status

1. Configuration and temporary credential loading: complete.
2. Direct Bedrock client and `ChatBedrockConverse` integration: complete.
3. Direct runtime coordinator integration: complete.
4. Direct CLI `init`, `aws-check`, `validate`, `run`, `resume`, and `inspect`: complete.
5. Opt-in bounded live Bedrock gate: implemented; a pass requires a configured model, credentials, network access, and explicit opt-in.
6. Model reproducibility metadata: deferred under the assumption that agent model configuration does not change during an execution.
7. Local operator UI: deferred and outside this handoff.

## Plan documents

1. [Configuration and credentials](01_CONFIGURATION_AND_CREDENTIALS.md)
2. [Model configuration and Bedrock client](02_MODEL_SELECTION_AND_BEDROCK.md)
3. [Executor and CLI integration](03_EXECUTOR_AND_CLI.md)
4. [Deferred web application](04_WEB_APPLICATION.md)
5. [Testing, security, and delivery](05_TESTING_SECURITY_AND_DELIVERY.md)
6. [Future ideas](../FUTURE_IDEAS.md)
