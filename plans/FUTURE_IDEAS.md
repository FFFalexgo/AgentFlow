# Future Ideas

These are possible directions, not committed implementation plans. Revisit them after the executor architecture is stable.

- Consider making Pydantic models the source of truth for structured graph, overlay, history, and runtime-result contracts.
- Consider generating published JSON Schemas from those models for non-Python consumers.
- Keep `memory.md` as Markdown unless a later design requires structured memory.
- Preserve schema compatibility, stable validation issues, and reproducible graph hashes in any future migration.

## Model reproducibility

The current design assumes the executor model configured in `config/agents.toml` does not change during an execution. Run and resume use the current configured model without storing a separate execution-level model snapshot.

Revisit execution-level model provenance only if executions must remain reproducible across configuration changes, deployments, machines, or long resume intervals. Possible future work includes:

- Store a sanitized, versioned model and AWS configuration snapshot in the workspace audit directory.
- Bind the snapshot to the execution ID.
- Reject material configuration changes during resume.
- Write the snapshot atomically.
- Never store credentials, sessions, clients, signed headers, or raw provider responses.

## Human input during execution

The executor has no complete lifecycle for stopping an active graph execution and waiting for additional human input. `needs_review` currently ends execution as a terminal status, and resume reconstructs that terminal status instead of continuing the paused node.

The visualization can append operator messages and documents to the current request, but adding them does not resume execution. Operator message text is not passed to later node attempts, while documents added during a running execution may become visible only according to timing. The request-update capability therefore exists without a defined pause, delivery, or continuation contract.
