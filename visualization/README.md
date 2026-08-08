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

Use a different reusable-input root when the inputs should live outside the project:

```powershell
& '.\.venv\Scripts\python.exe' -m visualization.server --input-root 'D:\AgentFlow Inputs'
```

## Frontend development

The compiled frontend under `frontend/dist` is a committed runtime asset. npm is needed only when changing files under `frontend/src`. Rebuild the packaged asset from `visualization/frontend` after a frontend change:

```powershell
npm install
npm run build
```

## Interface

- Validated graph package discovery under `graph/`.
- Optional execution-input discovery and safe folder import under `input/<policy_id>/<execution-input>/`.
- Session request attachments for images, JSON, Markdown, and other evidence files.
- A collapsed AgentFlow sidebar with Policy and Graph pages only.
- GitHub-style rendering of the original package policy markdown.
- A D3 DAG canvas with pan, zoom, node status, active-node lighting, and click-through details.
- Compact graph package, execution input, AWS control, and user request cards.
- A shared inspector for graph-node details and configured lifecycle-hook attempts.
- A clickable lifecycle strip in the live response card when pre-run or post-run hooks are configured.
- Live session and node usage for input, output, cache activity, model latency, and wall latency; finalized hook-agent usage is included in session totals.
- A preview mode that exercises the monitoring interface without invoking a model.
- A live mode that instantiates `PolicyGraph`, `ExecutionWorkspace`, and `ExecutionCoordinator` directly.
- A non-inference Bedrock connection check and available text model discovery.
- Session-only agent-role model selection used by preview and live runs.
- Request text and source metadata written to `inputs/user_input.json`.

## Live execution

Live execution uses the executor model selected in the current browser session. It is networked, may incur AWS charges, and creates a durable workspace under `runtime/<policy-id>/<execution-id>`.

An execution input is optional. The default reusable-input root is the project `input/` directory and can be changed with `--input-root`. The interface can import one browser-selected folder below the selected policy, or use an existing folder. Imports are limited to 500 files and 24 MB, and an existing folder is never overwritten. The reusable source folder is not modified.

Each user request or later operator message can include up to 10 files totaling 12 MB. Browser uploads remain in the active Python execution and are not written to the runtime workspace or checkpoint database. `inputs/user_input.json` stores only request text and source metadata.

An execution input can contain a `user_input.json` with a `sources` list. Each entry contains either `{"path": "..."}` for a read-only file accessible to Python or `{"url": "https://..."}` for an online source. Relative paths resolve from the project root. These sources are not copied into the runtime workspace. Agents receive opaque references and use `list_user_inputs` and `read_user_input` to open them on demand. Requested content is sent to the configured Bedrock model.

AWS credentials can be pasted into one interface field as `export AWS_NAME="value"` lines. The pasted block is held only in frontend memory for the browser session and is sent only for a connection check or live run. It is never written to disk, logged, returned in API responses, or included in diagnostics. Leaving the field empty uses the repository's normal boto3 credential chain.

## Human review boundary

The current `ExecutionCoordinator` treats `needs_review` as a terminal status. When that status is observed, the command dock expands and saves the operator's response into the active workspace. Continuing the same execution after review requires a future executor contract that can consume the response and advance or retry the reviewed node.

## Architecture

- `server.py` owns package validation, policy access, sanitized AWS operations, model assignments, execution lifecycle, static asset serving, and JSON routes.
- `frontend/src` contains the React pages, shadcn components, and D3 graph canvas.
- `frontend/dist` is the committed static application served directly by the Python process.

The frontend polls the local execution snapshot while a run is visible. For a live run, in-progress state comes from `ExecutionCoordinator.current_node_id` and `HookExecutor.current_hook_id`. Finalized node and hook status comes from the workspace's validated append-only history.
