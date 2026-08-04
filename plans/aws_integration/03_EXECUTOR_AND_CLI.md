# Executor and CLI Integration

## Objective

Run the existing executor through its configured Bedrock model while preserving graph traversal, workspace, history, validation, retry behavior, and capability restrictions.

## Completed runtime integration

- `ExecutionCoordinator` reads `[agents.executor].model_id` from `config/agents.toml`.
- It creates one shared Bedrock Runtime client through `src/aws` and constructs `ChatBedrockConverse` directly.
- It passes that chat model to `NodeExecutor` without aliases, catalogs, factories, or provider wrappers.
- Every node attempt records the sanitized model ID in finalized history.
- The Deep Agents harness continues to exclude `execute` and disables the general-purpose subagent.

## Direct coordinator integration

`ExecutionCoordinator` owns meaningful execution-session state:

- Current entry and node.
- Per-node attempt numbers.
- Terminal status.
- Model and node-executor resources.
- Run and resume loops.
- Deterministic routing and finalized history writes.

Finalized history remains the durable execution record. The coordinator reconstructs its in-memory position from that history during resume.

## CLI commands

```powershell
python -m executor validate POLICY_PACKAGE
python -m executor init EXECUTION_ID --policy-package PATH --inputs PATH
python -m executor aws-check
python -m executor aws-check --live
python -m executor run WORKSPACE --policy-package PATH
python -m executor resume WORKSPACE --policy-package PATH
python -m executor inspect WORKSPACE --policy-package PATH
```

The CLI loads graphs and workspaces directly and instantiates `ExecutionCoordinator` for run or resume. `init` validates `[agents.executor].model_id`. Run and resume use the current configured value and do not accept a model override. The current design assumes the configuration does not change during an execution. `aws-check` constructs the client without claiming connectivity. `aws-check --live` makes a minimal networked and potentially billable Converse request and emits only sanitized output.
