# Deferred Web Application

## Status

The web application is not part of the current handoff and has not been built.

## Future boundary

A future local operator interface should instantiate `PolicyGraph`, `ExecutionWorkspace`, and `ExecutionCoordinator` directly. It must use the executor model assigned in `config/agents.toml` and must not add credential fields or a model override for an existing execution.

The interface should remain a thin view over validated workspace state and finalized history. UI technology, layout, deployment, authentication, and concurrency should be selected only when that work is explicitly authorized.

## Security constraints

- Do not accept or display AWS credentials.
- Do not expose files outside configured workspace and policy roots.
- Label live checks and execution as networked and potentially billable.
- Display sanitized model, region, endpoint-host, status, history, evidence, and error information only.
- Use the current executor model configured in `config/agents.toml`.
