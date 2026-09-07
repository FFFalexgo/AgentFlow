# Testing, Security, and Delivery

## Completed offline coverage

AWS tests are located under `tests/aws`. Ordinary tests are deterministic, offline, and exclude the `live_aws` marker.

Coverage includes:

- Non-secret `config/aws.toml` loading and region precedence.
- Relative CA-bundle handling and Bedrock Runtime client arguments.
- Ignored `.env` credential loading through boto3.
- `config/agents.toml` executor model IDs.
- Sanitized diagnostics.
- Coordinator routing, retry, status, and resume behavior.
- CLI initialization, run, resume, inspection, and AWS checks.
- Existing bounded executor capability restrictions.

Required offline checks:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\aws -q
.\.venv\Scripts\python.exe -m pytest tests\executor\test_cli.py -q
.\.venv\Scripts\python.exe -m pytest tests\executor\test_workspace.py tests\executor\test_runtime.py tests\executor\test_resume.py -q
.\.venv\Scripts\python.exe -m pytest -q
git diff --check
```

## Live Bedrock gate

The opt-in `live_aws` test runs one bounded executor node through `ChatBedrockConverse`, verifies structured output and finalized history, and confirms the `execute` and general-purpose-subagent restrictions. It records only the model ID, region, dependency versions, latency, and usage metadata available at the integration boundary.

Run it only with an approved model, temporary credentials, network access, and explicit opt-in:

```powershell
$env:P2G_RUN_LIVE_AWS = "1"
.\.venv\Scripts\python.exe -m pytest tests\aws\test_live_bedrock.py -m live_aws -q
```

A missing model, credentials, or network path is a blocked live gate, not a successful result. The test must never fabricate a pass.

## Security review

- Never persist or print credentials, boto3 sessions, clients, signed headers, or raw AWS responses.
- Keep temporary credentials in the ignored project `.env` file.
- Use `bedrock:InvokeModel` as the minimum expected live invocation permission, with additional permissions only when the chosen model or execution mode requires them.
- Treat `aws-check` as construction-only and `aws-check --live` as explicitly networked and potentially billable.

## Delivery status

AWS foundation, direct coordinator integration, direct CLI integration, and the live-test implementation are complete. Model reproducibility metadata and UI work remain deferred. Delivery can claim a live pass only after the opt-in test genuinely completes against Bedrock.
