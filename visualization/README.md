# AgentFlow visualization

AgentFlow is a local shadcn-based interface over the repository's validated policy graph and executor boundaries. The Python backend serves the packaged static frontend and keeps graph loading, policy access, provider checks, and execution lifecycle behind a small JSON API.

## Run

Start the local visualization server from the project root. No Node.js or npm installation is required:

```powershell
./.venv/bin/python -m visualization.server
```

Leave that terminal running, then open [http://127.0.0.1:8766](http://127.0.0.1:8766).

Open [http://127.0.0.1:8766/blocks.html](http://127.0.0.1:8766/blocks.html) to review block registrations discovered under `graph/`. The viewer shows exact policy lines, task and information boundaries, source ranges, and inherited parent-section context.

If `python` in your shell points to the system interpreter instead of the repo venv, `python -m visualization.server` can fail with `ModuleNotFoundError: No module named 'boto3'`. Use the explicit `./.venv/bin/python` command above.

To stop the server, press `Ctrl+C` in the terminal.

Use a different local port when needed:

```powershell
./.venv/bin/python -m visualization.server --port 9000
```

## Frontend development

The compiled frontend under `frontend/dist` is a committed runtime asset. npm is needed only when changing files under `frontend/src`. Rebuild the packaged asset from `visualization/frontend` after a frontend change:

```powershell
npm install
npm run build
```

## Interface

- Validated graph package discovery under `graph/`.
- Read-only graph-resource summaries loaded from each package's `resources/` directory.
- Typed run requests with text and session-only documents for images, JSON, Markdown, and other evidence files.
- A collapsed AgentFlow sidebar with Policy, Graph, and Settings pages.
- GitHub-style rendering of the original package policy markdown.
- Block-reference review for labeled graph artifacts: read-only policy blocks with stable source line numbers, referenced/unreferenced states, node-to-block highlighting, and block-to-node reverse references.
- Source-line block registration review with task/info boundaries and inherited-context indicators.
- A D3 DAG canvas with pan, zoom, node status, active-node lighting, and click-through details.
- Compact graph context and run-request cards.
- A two-step Settings page for AWS Bedrock, OpenRouter, and Codex app-server: connect and fetch the provider catalog, then choose agent models and save the provider as active.
- A shared inspector for graph-node details and configured lifecycle-hook attempts.
- A clickable lifecycle strip in the live response card when pre-run or post-run hooks are configured.
- Live session and node usage for model-call count, per-tool call counts, input, output, cache activity, model latency, and wall latency; finalized hook-agent usage is included in session totals.
- An unchecked live-execution option that appends minimal detailed usage to `model-calls.jsonl`; preview runs ignore the option.
- A preview mode that exercises the monitoring interface without invoking a model.
- A live mode that instantiates `PolicyGraph`, `ExecutionWorkspace`, and `ExecutionCoordinator` directly.
- Provider checks and model discovery for Bedrock, the authenticated OpenRouter catalog, and the local Codex app-server catalog. Model-specific reasoning choices are shown when the provider reports them.
- Session-only provider, agent-role model, reasoning, and credential settings used by preview and live runs.
- Request text, `copy_user_docs: false`, and sanitized document metadata written to `request/request.json`.

## Live execution

Live execution uses the provider and agent models selected in the current browser session. AWS Bedrock and OpenRouter runs are networked and potentially billable. Codex app-server runs use the locally authenticated Codex account. Every live run creates a durable workspace under `runtime/<policy-id>/<execution-id>`.

`Record detailed model calls` is disabled by default. When selected for a live run, the server validates the boolean option and passes it to both node and hook executors. `node-history.json` remains the authoritative result, identity, status, and aggregate-usage record. `model-calls.jsonl` is optional diagnostics containing only per-call token and latency breakdowns.

Every execution receives an explicit `RunRequest`. The visualization sends request text, documents, and `copy_user_docs: false`; browser uploads remain in the active Python process and are not written to the runtime workspace or checkpoint database. `request/request.json` stores only request text, the retention flag, sanitized document metadata, and message associations.

Graph resources are separate developer-maintained package files. The interface shows their relative names and count as read-only graph context, while agents consult their copied workspace snapshot only when a node needs them. Request documents remain discoverable through `list_request_documents` and readable through `read_request_document`.

Provider secrets are held only in frontend memory for the browser session and sent only for a configuration check or live run. They are never written to disk, logged, returned in API responses, or included in diagnostics. AWS accepts the three standard `export AWS_...="..."` lines in one field; an empty field uses the normal boto3 credential chain. An empty OpenRouter key field uses `OPENROUTER_API_KEY`. Codex app-server uses the account already authenticated on the local machine.

## Human review boundary

The current `ExecutionCoordinator` treats `needs_review` as a terminal status. When that status is observed, the command dock expands and saves the operator's response into the active workspace. Continuing the same execution after review requires a future executor contract that can consume the response and advance or retry the reviewed node.

## Architecture

- `server.py` owns package validation, policy access, sanitized provider checks, model assignments, execution lifecycle, static asset serving, and JSON routes.
- `frontend/src` contains the React pages, shadcn components, and D3 graph canvas.
- `frontend/dist` is the committed static application served directly by the Python process.

The frontend polls the local execution snapshot while a run is visible. For a live run, in-progress state comes from `ExecutionCoordinator.current_node_id` and `HookExecutor.current_hook_id`. Finalized node and hook status comes from the workspace's validated append-only history.
