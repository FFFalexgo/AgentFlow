# Testing, Security, and Delivery

## Objective

Deliver the Bedrock integration in independently verifiable increments while keeping ordinary tests deterministic, offline, and free of secrets.

## Phase 1 gate: Configuration

Complete when:

- `config/aws.toml` loads through a strict typed schema.
- Corrected setting names are documented and enforced.
- Secret-shaped TOML keys are rejected.
- Runtime environment credentials resolve through a mocked boto3 session.
- Diagnostics are proven not to expose credential values.

Required checks:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\executor\aws -q
```

## Phase 2 gate: Model selection and client construction

Complete when:

- The model catalog exposes stable model-specific aliases.
- The executor default resolves through the catalog.
- A configured agent constructs `ChatBedrockConverse` with one mocked runtime client.
- Runtime endpoint and CA-bundle behavior are verified.
- No custom Bedrock message parser exists.

## Phase 3 gate: CLI executor run

Complete when:

- A new workspace persists sanitized model selection metadata.
- CLI run and resume use the persisted selection.
- One bounded node completes through a mocked Bedrock model.
- The current executor tests still pass.
- One opt-in live bounded-node test completes with approved credentials and model access.

Required offline checks:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\executor -q
.\.venv\Scripts\python.exe -m pytest -q
```

## Phase 4 gate: UI

Complete when:

- The UI and CLI list the same model catalog.
- The UI can validate, initialize, run, inspect, and resume through shared functions.
- All network calls are mocked in ordinary UI tests.
- UI output contains no credentials.
- The main flows pass visual and interaction review at desktop and narrow widths.

## Live-test policy

Live tests are opt-in and excluded from ordinary pytest runs. They must:

- Use a fresh bounded workspace.
- Use the explicitly selected model alias.
- Make the smallest request that validates the required Converse and structured-output behavior.
- Record model ID, region, package versions, latency, and available usage metadata.
- Avoid storing prompts or provider responses when they contain sensitive execution input.
- Report cost and limitations without fabricating estimates.

Do not add a generic connectivity ping. Bedrock Runtime has no universal no-cost ping that proves model-invocation permission. A configuration check and an explicitly billable live model check must remain distinct.

## IAM and network review

Confirm the runtime identity has only the actions required by the selected model and execution mode. Expected actions may include:

- `bedrock:InvokeModel`
- `bedrock:InvokeModelWithResponseStream` when streaming is enabled
- `bedrock:GetInferenceProfile` when an application inference profile requires it

Verify whether the runtime endpoint, STS access, and CA bundle are available from both CLI and UI hosts.

## Secret-safety review

Before delivery, search tracked and generated files for:

- AWS access-key patterns.
- Secret-access-key field names paired with values.
- Session tokens.
- Authorization headers.
- Raw boto3 credential objects.

Review logging, exception translation, Streamlit state, execution history, checkpoint data, test output, screenshots, and documentation examples.

## Documentation

Add concise durable documentation under `docs/` covering:

- `config/aws.toml` and `config/agents.toml`.
- How to inject temporary credentials before starting CLI or UI processes.
- How to select a model for a new execution.
- CLI initialization, diagnostics, run, resume, and inspect commands.
- UI startup and limitations.
- Required IAM actions.
- Custom endpoint and CA-bundle troubleshooting.
- Credential expiry and restart behavior.

## Final delivery gate

Delivery is complete when:

- All offline tests pass.
- One approved opt-in live bounded-node run passes.
- Model selection is reproducible across resume.
- CLI and UI share the same execution path.
- No credential values are persisted or displayed.
- Documentation describes the exact configuration and operational workflow.
