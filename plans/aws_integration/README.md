# AWS Bedrock Executor Integration Plan

## Purpose

Add AWS Bedrock as an execution backend for the existing typed-graph executor, expose a complete CLI workflow, and provide a small local web application for launching and inspecting runs.

The implementation must reuse `ExecutionCoordinator`, `ExecutionWorkspace`, and `NodeExecutor`. AWS integration is a model-construction boundary, not a second executor.

## Confirmed decisions

- Store non-secret AWS settings in `config/aws.toml`.
- Load temporary AWS credentials from the ignored project `.env` file.
- Use the corrected AWS and Bedrock setting names.
- Obtain temporary AWS credentials from the standard process environment at runtime.
- Never store credentials in TOML, the UI, logs, checkpoints, history, or diagnostics.
- Add a cloud-neutral model-selection layer between the executor and AWS Bedrock.
- Use model-specific aliases such as `claude_sonnet`, not provider-prefixed executor model keys.
- Let the CLI use the executor's configured default model unless the user selects another registered model for a new execution.
- Let the future UI list the same validated model catalog used by the CLI.
- Keep one selected model for the lifetime of an execution so resume behavior is reproducible.

## Planned modules and configuration

```text
config/
    agents.toml
    aws.toml
src/executor/
    models.py
    aws/
        __init__.py
        settings.py
        bedrock.py
    ui/
        __init__.py
        app.py
```

`models.py` is the middle layer. It loads model definitions, returns choices for CLI and UI, resolves the selected model into a LangChain chat model, and returns sanitized model metadata for execution records.

The shared `aws` package owns boto3, botocore, and `ChatBedrockConverse` construction. The graph runtime remains unaware of regions, endpoints, CA bundles, credentials, and cloud-provider APIs.

## Delivery order

1. Implement and test the AWS settings contract.
2. Implement the model catalog and Bedrock model construction.
3. Connect selected models to `NodeExecutor` and persist the selection.
4. Add CLI initialization, selection, diagnostics, run, and resume flows.
5. Add the local operator UI using the same application functions.
6. Add opt-in live verification, documentation, and security review.

Do not start the UI until one bounded executor node completes through Bedrock from the CLI.

## Plan documents

1. [Configuration and credentials](01_CONFIGURATION_AND_CREDENTIALS.md)
2. [Model selection and Bedrock client](02_MODEL_SELECTION_AND_BEDROCK.md)
3. [Executor and CLI integration](03_EXECUTOR_AND_CLI.md)
4. [Web application](04_WEB_APPLICATION.md)
5. [Testing, security, and delivery](05_TESTING_SECURITY_AND_DELIVERY.md)

## Current baseline

At planning time, the repository already declares `boto3`, `botocore`, and `langchain-aws`. The existing executor test suite passes with 130 tests.
