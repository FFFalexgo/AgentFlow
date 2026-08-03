# Executor and CLI Integration

## Objective

Run the existing executor through a selected Bedrock model without duplicating graph traversal, workspace, history, validation, or retry behavior.

## Executor integration

Update the current model-loading boundary so `NodeExecutor` receives the resolved chat model while the execution coordinator retains sanitized model provenance.

Required behavior:

- Resolve the selected model once per execution session, not once per node attempt.
- Reuse the configured chat model across fresh Deep Agent attempts.
- Preserve the existing creation of a fresh Deep Agent for every attempt.
- Keep graph routing, retries, history validation, memory, checkpoints, permissions, and skill bindings unchanged.
- Record the model alias and resolved model ID for every attempt.
- Never record AWS credentials, raw boto3 sessions, clients, endpoints containing secret query data, or provider responses.

The Deep Agents harness restrictions that remove `execute` and disable the general-purpose subagent must still apply to the prebuilt Bedrock chat model. Harness registration should use the internally derived canonical model key.

## Persisted execution selection

Persist a small sanitized execution configuration snapshot when a workspace is initialized. The exact file and schema should follow the existing workspace audit conventions.

The snapshot contains:

- Execution ID.
- Selected model alias.
- Resolved model ID.
- Model-catalog fingerprint.
- AWS region.
- Runtime endpoint host or a marker for the standard endpoint.
- Non-secret inference parameters.

It contains no credentials or complete raw provider configuration.

Resume validates this snapshot before creating the model. If the selected catalog definition has changed materially, resume fails with an actionable message rather than silently changing the model.

## CLI commands

Keep the existing `validate`, `run`, `resume`, and `inspect` commands. Add the missing initialization and AWS diagnostic flows.

### `aws-check`

```powershell
python -m executor aws-check --model claude_sonnet
python -m executor aws-check --model claude_sonnet --live
```

Without `--live`, the command loads configuration and constructs the client only. With `--live`, it performs a minimal model request, lets boto3 report configuration or connection failures, and clearly labels that it can incur cost.

### `init`

```powershell
python -m executor init EXECUTION_ID --policy-package PATH --inputs PATH --model claude_sonnet
```

The model option defaults to the executor assignment. Initialization loads AWS and agent model configuration before creating the workspace.

### `run` and `resume`

`run` and `resume` load the model selection from the workspace snapshot. They do not accept a casual model override.

An explicit migration or restart workflow may be designed later if changing a model during an execution becomes a real requirement.

## Shared application functions

Extract only the small operations that CLI and UI genuinely share:

- List available models.
- Check AWS/model readiness.
- Initialize an execution.
- Run an initialized execution.
- Resume an execution.
- Load status and finalized history.

Use focused functions rather than an application service class unless shared state proves necessary. Both interfaces must call the same functions and receive typed or validated results.

## CLI tests

Add tests for:

- Default model selection.
- Explicit model selection during initialization.
- Unknown model aliases.
- Configuration-only and mocked live diagnostics.
- Workspace model-selection persistence.
- Run and resume using the persisted selection.
- Rejection of model drift.
- Existing CLI compatibility and deterministic error output.

No ordinary CLI test may contact AWS.
