# Agent Model Configuration and Bedrock Client

## Objective

Add project-wide agent model configuration so each agent can use a different model while provider-specific construction remains internal.

## Agent configuration

Use `config/agents.toml` as the single agent model configuration.

```toml
[agents.executor]
# model_id = "<approved-executor-fallback-model-id>"
```

The table key identifies the agent, not a model family. This allows the executor and validator to use different model classes. `model_id` is a manually configured fallback and remains omitted until an approved value is supplied.

`config/agents.toml` is the model source used during execution. Each agent uses a Bedrock `model_id`. Deep Agents harness registration remains internal, so provider-specific syntax does not leak into agent configuration.

## Middle-layer API

Add one TOML loader in `src/aws/settings.py` that returns Bedrock model IDs keyed by agent name. Do not add a model-definition class or selection, listing, metadata, provider-factory, or resolution wrappers around this mapping.

The execution boundary directly selects the `executor` entry and reports a missing executor or model ID before constructing the model.

## Bedrock construction

Add `src/aws/bedrock.py` with one function that:

1. Load AWS settings without duplicating boto3 validation.
2. Create a boto3 session using the standard runtime credential chain.
3. Create one `bedrock-runtime` client with the selected region, required endpoint, botocore retry and timeout configuration, and optional CA bundle.
4. Return the configured runtime client.

At execution runtime construction, construct `langchain_aws.ChatBedrockConverse` directly from the configured model ID and runtime client. No custom Bedrock payload serializer or response parser is needed. `ChatBedrockConverse` and LangChain remain responsible for Converse messages, tool calls, streaming support, and structured output integration.

The executor passes the configured `ChatBedrockConverse` object to `create_deep_agent`. It does not pass a raw model ID or a `bedrock_converse:` provider string.

## Model configuration behavior

- CLI initialization uses the model assigned to the executor agent.
- Run and resume use the executor model currently assigned in `config/agents.toml`.
- The current design assumes this configuration does not change during an execution.
- Historical model binding and configuration-drift detection are deferred until that assumption no longer holds.

## Diagnostics

Provide two diagnostic levels:

- Configuration check: loads TOML and constructs the client without claiming that Bedrock is reachable or the settings work.
- Live check: performs an explicitly requested minimal Converse invocation against the selected model.

The diagnostic output may include the agent, model ID, region, endpoint host, and CA-bundle path. It must not include credentials, signed headers, or raw provider responses. Credential and connection errors come from the live boto3 operation.

## Unit tests

Use fake boto3 sessions and clients to test:

- Agent model configuration validation.
- Executor model configuration loading.
- Runtime client arguments.
- CA bundle propagation.
- Chat model construction.
- Missing executor model handling.
- Absence of secrets from errors and diagnostics.
