# AgentFlow visualization

AgentFlow is a local shadcn-based interface over the repository's validated policy graph and executor boundaries. The Python backend serves the packaged static frontend and keeps graph loading, policy access, AWS checks, and execution lifecycle behind a small JSON API.

## Run

No Node.js or npm installation is required. From the project root:

```powershell
& '.\.venv\Scripts\python.exe' -m visualization.server
```

Open [http://127.0.0.1:8766](http://127.0.0.1:8766).

Use a different local port when needed:

```powershell
& '.\.venv\Scripts\python.exe' -m visualization.server --port 9000
```

## Frontend development

The compiled frontend under `frontend/dist` is a committed runtime asset. npm is needed only when changing files under `frontend/src`. Rebuild the packaged asset from `visualization/frontend` after a frontend change:

```powershell
npm install
npm run build
```

## Interface

- Validated graph package discovery under `graph/`.
- Optional execution-input discovery under `input/<policy_id>/<execution-input>/`.
- A collapsed AgentFlow sidebar with Policy and Graph pages only.
- GitHub-style rendering of the original package policy markdown.
- A D3 DAG canvas with pan, zoom, node status, active-node lighting, and click-through details.
- Compact graph package, execution input, AWS control, and user request cards.
- A node inspector for prompts, required outputs, guidance, controls, references, model, results, and errors.
- A preview mode that exercises the monitoring interface without invoking a model.
- A live mode that instantiates `PolicyGraph`, `ExecutionWorkspace`, and `ExecutionCoordinator` directly.
- A non-inference Bedrock connection check and available text model discovery.
- Agent-role model assignment persisted to `config/agents.toml`.
- Runtime user request staging and subsequent operator messages written to the live workspace `inputs/` directory.

## Live execution

Live execution uses the executor model assigned in `config/agents.toml`. It is networked, may incur AWS charges, and creates a durable workspace under `runtime/<policy-id>/<execution-id>`.

An execution input is optional. When selected, the server copies the contents of `input/<policy_id>/<execution-input>/` into the new workspace and writes the current request to `inputs/user-request.txt`. The reusable source folder is not modified. If no folder is selected, the workspace contains only the runtime request.

AWS access keys entered in the interface are masked and held only in frontend memory long enough to make the requested connection check or live run. They are never written to disk, logged, returned in API responses, or included in diagnostics. Leaving the fields empty uses the repository's normal boto3 credential chain.

## Human review boundary

The current `ExecutionCoordinator` treats `needs_review` as a terminal status. When that status is observed, the command dock expands and saves the operator's response into the active workspace. Continuing the same execution after review requires a future executor contract that can consume the response and advance or retry the reviewed node.

## Architecture

- `server.py` owns package validation, policy access, sanitized AWS operations, model assignments, execution lifecycle, static asset serving, and JSON routes.
- `frontend/src` contains the React pages, shadcn components, and D3 graph canvas.
- `frontend/dist` is the committed static application served directly by the Python process.

The frontend polls the local execution snapshot while a run is visible. For a live run, in-progress state comes from `ExecutionCoordinator.current_node_id`, and finalized status comes from the workspace's validated append-only history.
