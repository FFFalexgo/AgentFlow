# Web Application

## Objective

Build a local, single-user operator interface for selecting a registered model, initializing an execution, running or resuming it, and inspecting finalized history.

The first version is an internal execution console, not a hosted multi-user control plane.

## Technology choice

Use Streamlit as an optional UI dependency unless deployment requirements change before implementation.

Reasons:

- The executor is Python and synchronous.
- The application is initially local and single-user.
- Streamlit can provide forms, status panels, and history inspection without adding an API server and separate frontend build.
- The existing durable workspace and resume semantics provide a safe recovery boundary for interrupted sessions.

Add the dependency under a `ui` optional dependency group so CLI-only installations do not require it.

## Information architecture

The page has one job: launch, observe, inspect, and recover a typed-graph execution.

```text
+ Bedrock readiness: configured model, region, endpoint, credentials +
| Execution setup                 | Typed execution rail              |
| Policy package                  | Observe: completed                |
| Inputs                          | Process: running                  |
| Execution ID                    | Decide: pending                   |
| Model selector                  | Selected attempt details          |
| Skill sources                   |                                   |
| Validate  Initialize and run    |                                   |
+ Finalized history, evidence, errors, and resume action ------------+
```

## Visual direction

Treat the UI as an audit instrument derived from typed graphs rather than a generic cloud dashboard.

- Slate ink: `#172033` for primary text and navigation.
- Ledger surface: `#F5F7FA` for the application background.
- AWS signal: `#FF9900` only for the active execution and primary run action.
- Completed teal: `#087E8B` for validated and completed states.
- Failure red: `#B42318` for errors requiring intervention.
- Use a readable system sans-serif for controls and Cascadia Mono or an equivalent local monospace face for IDs, model names, paths, and evidence references.

The signature element is a graph-derived vertical execution rail. It displays real node category, attempt, route, and status data from finalized history. Decorative nodes or invented progress are not allowed.

## User flows

### New execution

1. Load the model catalog and select the configured default.
2. Enter or select the policy package, input directory, execution ID, and optional skill sources.
3. Validate inputs and AWS readiness.
4. Initialize the workspace with the selected model.
5. Run the executor with a visible blocking progress state.
6. Render final status, history, evidence references, and the workspace location.

### Resume execution

1. Select an existing workspace and original policy package.
2. Load its persisted model selection.
3. Validate configuration and model-catalog consistency.
4. Resume through the existing coordinator.
5. Refresh the execution rail and history.

### Inspect execution

1. Load a complete workspace without invoking AWS.
2. Show execution status, model provenance, attempts, routes, evidence, and failure messages.
3. Offer resume only when the history and workspace state permit it.

## Security and behavior constraints

- Do not provide credential input fields.
- Do not display credential values or session tokens.
- Do not expose arbitrary files outside the configured local roots.
- Validate all server-side paths with the existing workspace rules.
- Disable duplicate run actions while one invocation is active.
- Label live diagnostics and runs as networked, potentially billable actions.
- Render errors as actionable instructions without raw AWS responses.
- Preserve keyboard access, visible focus, sufficient contrast, and responsive layout.
- Respect reduced-motion settings; the execution rail does not need ambient animation.

## Initial limitations

- One local operator.
- One active run per UI session.
- Blocking execution with a progress indicator.
- No authentication or remote file upload.
- No arbitrary model parameters entered through the UI.
- No model switching after workspace initialization.

Background workers, remote deployment, authentication, multi-user isolation, cancellation, and queued runs require a separate design once those needs are confirmed.

## UI tests

Use Streamlit's test support where practical and mock every AWS and model call.

Cover:

- Default and alternate catalog selection.
- Validation errors.
- Initialization and run action states.
- Duplicate-action prevention.
- Completed, failed, blocked, and needs-review displays.
- Resume flow.
- Secret absence from rendered output.
- Basic responsive and keyboard-oriented browser smoke checks before delivery.
