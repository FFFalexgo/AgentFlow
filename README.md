# Policy-to-Skill Typed Graph

This project turns policy documents into validated, executable graph packages and runs those packages as bounded AI workflows. A graph defines typed nodes, deterministic routing, policy references, optional skills, reusable resources, and lifecycle hooks. The executor runs one node attempt at a time, validates the model's structured result, persists dynamic runtime state, and records durable execution history.

The repository currently contains:

- JSON Schemas and examples for graphs, overlays, and node history.
- A policy-to-graph authoring skill under `p2g/policy2graph`.
- A Python executor built around Deep Agents and LangGraph.
- AWS Bedrock, Codex app-server, and OpenRouter model providers for CLI execution.
- A local visualization with graph inspection, preview execution, and AWS-backed live execution.
- A generated paystub fixture that demonstrates a complete policy graph package.

## How the project fits together

```text
Policy or SOP
    |
    v
Policy-to-graph authoring
    |
    v
Graph package
  graph.json + optional overlay/hooks/resources/skills
    |
    v
Executor
  validate -> initialize workspace -> run or resume
    |
    v
Runtime workspace
  runtime state + node history + checkpoints + optional model-call diagnostics
```

Graph routing and validation are deterministic. Models are used for semantic node and agent-backed hook work; the executor remains responsible for attempts, routing, persistence, and schema enforcement.

## Repository layout

| Folder | Purpose |
| --- | --- |
| `config/` | Non-secret runtime configuration. `agents.toml` selects the global provider and per-agent models; `aws.toml` configures the Bedrock client. |
| `docs/` | Durable executor architecture, data-model, lifecycle-hook, module, and AI-provider documentation. |
| `fixtures/` | Checked-in example inputs and generated graph packages. `fixtures/paystub/package` is the main runnable example. |
| `notebook/` | Exploratory notebooks for Bedrock execution and checkpoint inspection. |
| `p2g/` | Policy-to-graph authoring skill, supporting references, schemas, and scripts. It produces graph packages; it is separate from runtime execution. |
| `plans/` | Historical and forward-looking implementation plans. These are design records rather than runtime dependencies. |
| `policy/` | Source policy documents used for authoring and experimentation. |
| `schema/` | JSON Schemas, examples, and human-readable documentation for graph, overlay, memory, and history contracts. |
| `src/aws/` | AWS Bedrock settings and client construction. |
| `src/codex/` | LangChain chat-model adapter backed by Codex app-server and a ChatGPT subscription. |
| `src/executor/` | CLI, graph loading, validation, Deep Agents integration, hooks, scheduling, usage collection, workspaces, and persistence. |
| `src/openrouter_client/` | OpenRouter LangChain model construction and API-key loading. |
| `tests/` | Offline unit and integration tests grouped by AWS, Codex, executor, and visualization. |
| `visualization/` | Python HTTP server, React source, and committed production frontend bundle. |

## Requirements

- Python 3.11 or newer, but lower than Python 4.
- PowerShell for the Windows examples below. Equivalent POSIX commands are also provided.
- One configured AI provider for live CLI execution.
- Node.js and npm only when modifying the visualization frontend. The compiled frontend is already checked in.

## Python setup

Run these commands from the repository root.

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install ".[dev]"
$env:PYTHONPATH = "src"
```

### macOS or Linux

```bash
python3.11 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install ".[dev]"
export PYTHONPATH=src
```

The project is installed normally rather than in editable mode. Setting `PYTHONPATH=src` makes commands use the current source tree. Set it again in each new shell, or configure it in your IDE terminal environment.

Run the offline test suite to verify the installation:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
```

The default pytest configuration excludes the networked and potentially billable `live_aws` tests.

## AI provider setup

Provider and model selection have two levels in `config/agents.toml`:

1. Top-level `provider` selects `aws`, `codex`, or `openrouter` for the execution.
2. `agents.executor` and `agents.hook` select the model and, where supported, reasoning effort for that provider.

Example:

```toml
provider = "codex"

[agents.executor.models]
codex = "gpt-5.6-luna"
aws = "global.anthropic.claude-sonnet-5"
openrouter = "deepseek/deepseek-v4-flash"

[agents.executor.reasoning]
codex = "medium"
openrouter = "high"

[agents.hook.models]
codex = "gpt-5.6-sol"
aws = "global.anthropic.claude-sonnet-5"
openrouter = "anthropic/claude-sonnet-5"

[agents.hook.reasoning]
codex = "medium"
openrouter = "high"
```

The command-line `--provider` option temporarily overrides the top-level provider. It does not change `config/agents.toml` or persist provider selection in the workspace.

### Codex app-server

The Codex provider uses the `openai-codex` Python SDK and an authenticated Codex app-server. It does not run `codex exec` and does not require an OpenAI Platform API key. It is suitable for local runs backed by an eligible ChatGPT subscription.

Check authentication:

```powershell
& .\.venv\Scripts\python.exe -m executor codex-check
```

Authenticate through ChatGPT device login when needed:

```powershell
& .\.venv\Scripts\python.exe -m executor codex-login
```

Then set `provider = "codex"` in `config/agents.toml`, or pass `--provider codex` to `init`, `run`, or `resume`.

### OpenRouter

Create an ignored `.env` file in the repository root:

```dotenv
OPENROUTER_API_KEY=your-openrouter-api-key
```

Configure OpenRouter model slugs under both agent roles in `config/agents.toml`, then set `provider = "openrouter"` or pass `--provider openrouter`.

OpenRouter requests are networked and may be billable. Prompts, tool definitions, tool results, and supported request content may be sent to OpenRouter and the selected upstream provider.

### AWS Bedrock

Put credentials in the ignored `.env` file, or use any standard Boto3 credential source:

```dotenv
AWS_ACCESS_KEY_ID=your-access-key-id
AWS_SECRET_ACCESS_KEY=your-secret-access-key
AWS_SESSION_TOKEN=your-session-token
```

`AWS_SESSION_TOKEN` is needed only for temporary credentials. An AWS profile can be used instead:

```dotenv
AWS_PROFILE=your-profile
```

Review `config/aws.toml` before running. Set the correct Region and endpoint for your environment. The checked-in `aws_ca_bundle` value is machine-specific; remove it unless your environment requires that exact custom CA bundle, or replace it with a valid local path.

Construct the Bedrock client without inference:

```powershell
& .\.venv\Scripts\python.exe -m executor aws-check
```

Make a networked, potentially billable one-token request:

```powershell
& .\.venv\Scripts\python.exe -m executor aws-check --live
```

Detailed provider setup and trust boundaries are documented in `docs/ai-provider/`.

## Graph package structure

The executor receives a package directory rather than a standalone graph file. A typical package contains:

```text
package/
|-- graph.json              required typed graph
|-- policy.md               policy source referenced by graph.json
|-- overlay.json            optional human-authored guidance and hooks
|-- hooks/                  optional lifecycle-hook Python sources
|-- resources/              optional reusable reference files
`-- skills/                 optional Deep Agents skill directories
```

The checked-in example is `fixtures/paystub/package`. Its sibling `fixtures/paystub/artifacts` contains authoring and review artifacts; those files are not part of the runtime package.

Validate a package before execution:

```powershell
& .\.venv\Scripts\python.exe -m executor validate fixtures\paystub\package
```

## Run the executor CLI

### 1. Initialize a workspace

The paystub fixture contains a pre-run hook that expects a paystub request document. Supply your own local document path and explicitly retain it in the workspace:

```powershell
$init = & .\.venv\Scripts\python.exe -m executor init `
  --policy-package fixtures\paystub\package `
  --request-text "Validate this paystub." `
  --request-file C:\path\to\paystub.png `
  --retain-documents | ConvertFrom-Json

$workspace = $init.workspace
$workspace
```

By default, the workspace is created under:

```text
runtime/<policy-id>/<execution-id>/
```

Use `--workspace-store-root <directory>` during initialization to choose another workspace store.

### 2. Run the graph

Use the provider selected in `config/agents.toml`:

```powershell
& .\.venv\Scripts\python.exe -m executor run $workspace `
  --policy-package fixtures\paystub\package
```

Override the provider for this command:

```powershell
& .\.venv\Scripts\python.exe -m executor run $workspace `
  --policy-package fixtures\paystub\package `
  --provider openrouter
```

Enable optional per-model-call token and latency diagnostics:

```powershell
& .\.venv\Scripts\python.exe -m executor run $workspace `
  --policy-package fixtures\paystub\package `
  --record-model-calls
```

### 3. Inspect or resume

Print validated finalized history:

```powershell
& .\.venv\Scripts\python.exe -m executor inspect $workspace `
  --policy-package fixtures\paystub\package
```

Resume an interrupted or retryable execution:

```powershell
& .\.venv\Scripts\python.exe -m executor resume $workspace `
  --policy-package fixtures\paystub\package
```

The original policy package must be supplied again for `run`, `resume`, and `inspect` so the executor can verify graph identity and reconstruct package-bound behavior.

## Run SOP-Bench

The repository includes runners for evaluating an AgentFlow graph and control agents against a local [SOP-Bench](benchmarks/SOP-Bench) checkout. These runs use the Codex provider, so authenticate first with `python -m executor codex-check`. They make live model calls and may incur usage charges.

Run a small AgentFlow smoke evaluation:

```powershell
& .\.venv\Scripts\python.exe scripts\run_sop_bench_agentflow.py `
  --benchmark referral_abuse_detection_v2 `
  --package graph\referral_abuse_detection_v2 `
  --output-dir results\sopbench-referral-abuse-smoke `
  --num-tasks 5 `
  --max-workers 1 `
  --model gpt-5.6-luna `
  --reasoning-effort medium
```

Pass `--start-index` to select a task range, increase `--num-tasks` for a larger evaluation, and use `--overwrite` to rerun tasks already recorded in the output directory. The runner resumes existing task results by default. Use `scripts/run_sop_bench_baseline.py` for the raw-policy Deep Agent control, or `scripts/run_sop_bench_function_calling.py` for the native tool-calling control.

Each run writes outputs below its `--output-dir`:

| File | Purpose |
| --- | --- |
| `*_results.json` | Benchmark score summary, including `num_correct`, `num_tasks`, `task_success_rate`, completion rate, and tool accuracy. Use `num_correct / num_tasks` as overall task accuracy. |
| `*_task_results.jsonl` | Per-task predictions, expected outputs, success flags, errors, and tool calls. |
| `metrics_summary.json` | Cost and performance totals/averages: calls, tokens, latency, and execution time. It intentionally does not contain accuracy. |
| `task_metrics.csv` | Per-task cost and performance metrics. |

## Runtime outputs

Each workspace contains the execution's durable state:

| Path | Purpose |
| --- | --- |
| `.complete` | Marks a fully initialized workspace. |
| `.agents/executor.md` | Snapshot of stable executor instructions. |
| `audit/` | Graph, overlay, hook-source, and checkpoint provenance. |
| `resources/` | Copied package resources available during execution. |
| `request/request.json` | Sanitized request metadata. |
| `request/files/` | Retained request documents when explicitly requested. |
| `runtime-state.json` | Executor-owned dynamic key/value state passed between nodes. |
| `node-history.json` | Validated finalized node and hook attempts, including aggregate usage. |
| `model-calls.jsonl` | Optional detailed call usage created by `--record-model-calls`. |

`node-history.json` is the authoritative resume record. Raw LangGraph checkpoints are diagnostic and interruption state, not the scheduling source of truth.

## Run the visualization

The Python server serves the already-built frontend, so Node.js is not required for normal use.

Start the local server:

```powershell
& .\.venv\Scripts\python.exe -m visualization.server
```

Open [http://127.0.0.1:8766](http://127.0.0.1:8766).

Use another host or port when necessary:

```powershell
& .\.venv\Scripts\python.exe -m visualization.server `
  --host 127.0.0.1 `
  --port 9000
```

The visualization supports two execution modes:

- Preview simulates graph transitions and does not call an AI provider.
- Live creates a real workspace and currently constructs AWS Bedrock models. Configure AWS before using live mode. CLI execution is the current path for Codex app-server and OpenRouter.

### Frontend development

Only frontend contributors need Node.js and npm:

```powershell
Set-Location visualization\frontend
npm install
npm run build
```

The build updates `visualization/frontend/dist`, which is the committed bundle served by Python. Useful additional commands are `npm run typecheck`, `npm run lint`, and `npm run dev`.

## Tests

Run all default offline tests:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q
```

Run a focused area:

```powershell
& .\.venv\Scripts\python.exe -m pytest tests\executor -q
& .\.venv\Scripts\python.exe -m pytest tests\visualization -q
& .\.venv\Scripts\python.exe -m pytest tests\codex -q
```

Live-provider tests are intentionally opt-in because they require credentials, network access, and may incur cost.

## Further documentation

- `docs/executor/architecture.md`: execution lifecycle, workspace layout, and trust boundaries.
- `docs/executor/data-model.md`: graph, overlay, history, and runtime data relationships.
- `docs/executor/module-reference.md`: source-module responsibilities and APIs.
- `docs/executor/hooks-design.md`: lifecycle-hook authoring and execution.
- `docs/ai-provider/`: AWS, Codex app-server, and OpenRouter setup and limitations.
- `schema/`: executable contracts and schema-specific guides.
- `visualization/README.md`: visualization behavior and frontend architecture.

## Security and operational notes

- Never commit `.env`, API keys, AWS credentials, Codex authentication data, request documents, or generated runtime workspaces.
- Review provider data-retention, routing, and billing policies before sending sensitive documents.
- Use `--retain-documents` only when request files should be copied into a durable workspace.
- Treat graph packages, overlays, hooks, resources, and skills as reviewed executable inputs.
- Keep schema definitions, examples, validators, and documentation synchronized when changing a persistence contract.
