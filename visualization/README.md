# AgentFlow visualization

AgentFlow is a local shadcn-based interface over the repository's validated policy graph and executor boundaries. The Python backend serves a compiled Vite React frontend and keeps graph loading, policy access, AWS checks, and execution lifecycle behind a small JSON API.

## Build

From `visualization/frontend`:

```powershell
npm install
npm run build
```

## Run

From the project root:

```powershell
& 'C:\Coding\Policy-to-skill-typed-graph_v0\.venv\Scripts\python.exe' -m visualization.server
```

Open [http://127.0.0.1:8766](http://127.0.0.1:8766).

Use a different local port when needed:

```powershell
& 'C:\Coding\Policy-to-skill-typed-graph_v0\.venv\Scripts\python.exe' -m visualization.server --port 9000
```

## Interface

- Validated graph package discovery under `fixtures`, `data`, and `SOPstruct-adapter`.
- A collapsed AgentFlow sidebar with Policy and Graph pages only.
- GitHub-style rendering of the original package policy markdown.
- A D3 DAG canvas with pan, zoom, node status, active-node lighting, and click-through details.
- Compact graph package, AWS control, and user request cards.
- A node inspector for prompts, required outputs, guidance, controls, references, model, results, and errors.
- A preview mode that exercises the monitoring interface without invoking a model.
- A live mode that instantiates `PolicyGraph`, `ExecutionWorkspace`, and `ExecutionCoordinator` directly.
- A non-inference Bedrock connection check and available text model discovery.
- Agent-role model assignment persisted to `config/agents.toml`.
- Bulk user request staging and subsequent operator messages written to `inputs/operator-messages.jsonl` in a live workspace.

## Live execution

Live execution uses the executor model assigned in `config/agents.toml`. It is networked, may incur AWS charges, and creates a durable workspace under `runtime/<policy-id>/<execution-id>`.

AWS access keys entered in the interface are masked and held only in frontend memory long enough to make the requested connection check or live run. They are never written to disk, logged, returned in API responses, or included in diagnostics. Leaving the fields empty uses the repository's normal boto3 credential chain.

## Human review boundary

The current `ExecutionCoordinator` treats `needs_review` as a terminal status. When that status is observed, the command dock expands and saves the operator's response into the active workspace. Continuing the same execution after review requires a future executor contract that can consume the response and advance or retry the reviewed node.

## Architecture

- `server.py` owns package validation, policy access, sanitized AWS operations, model assignments, execution lifecycle, static asset serving, and JSON routes.
- `frontend/src` contains the React pages, shadcn components, and D3 graph canvas.
- `frontend/dist` is the ignored Vite build output served by the Python process.

The frontend polls the local execution snapshot while a run is visible. For a live run, in-progress state comes from `ExecutionCoordinator.current_node_id`, and finalized status comes from the workspace's validated append-only history.
