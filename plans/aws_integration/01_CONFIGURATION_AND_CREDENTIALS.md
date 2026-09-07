# Configuration and Credentials

## Objective

Define one small, non-secret AWS configuration contract while leaving configuration checks and temporary credential rotation to the standard AWS SDK.

## Non-secret TOML configuration

Create `config/aws.toml` with lower-case TOML keys based on the corrected AWS names.

```toml
[aws]
aws_default_region = "us-east-1"
bedrock_runtime_region = "us-east-1"
bedrock_runtime_endpoint_url = "https://bedrock-runtime.us-east-1.amazonaws.com"
credential_source = ".env"
connect_timeout = 10
read_timeout = 120
max_attempts = 3
retry_mode = "standard"
# aws_ca_bundle = "C:/path/to/corporate-ca.pem"
```

The checked-in configuration provides the runtime endpoint. `aws_ca_bundle` may be omitted when the standard AWS trust store is sufficient.

Region selection is deterministic:

1. Use `bedrock_runtime_region` when present.
2. Otherwise use `aws_default_region`.
3. Let boto3 report a missing or invalid region when the client connects.

The loader does not reproduce boto3 validation for regions, endpoints, credentials, or TLS configuration.

## Temporary credentials

The runtime credential contract remains:

- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`
- `AWS_SESSION_TOKEN`

These values are loaded from the ignored project `.env` file before the boto3 session is created. boto3 then reads them through its standard credential provider chain.

Do not add credential values to `config/aws.toml`. Keep them only in the ignored project `.env` file.

The configuration states `credential_source = ".env"`. It does not redefine the standard environment-variable names.

## Settings implementation

Add `src/aws/settings.py` with a small frozen dataclass that:

- Loads `config/aws.toml` from an explicit path with the repository config as the default.
- Selects the runtime region before the default region.
- Carries botocore timeout and retry settings used during client construction.
- Resolves a relative CA-bundle path without checking its contents or existence.
- Passes values through without validating regions, endpoints, credentials, or TLS settings.
- Stores no credential values.
- Produces a sanitized diagnostic dictionary.

Do not use Pydantic or build a parallel configuration-validation layer. boto3 and the service connection remain the authority for whether AWS settings work.

## Runtime credential behavior

At client construction time:

- Load the standard AWS variables from the ignored project `.env` without overriding variables already present in the process environment.
- Create a boto3 session without passing explicit access-key arguments.
- Allow boto3 to resolve the loaded temporary credentials.
- Let boto3 report credential, region, endpoint, CA-bundle, and connection failures.
- Never serialize credential values or provider responses.

Credential expiry may be reported only as a timestamp if boto3 exposes it safely. Do not print tokens or derived authorization headers.

## Configuration tests

Add deterministic tests for:

- Checked-in configuration loading.
- Pass-through behavior for values boto3 will validate.
- Region precedence.
- Missing and malformed TOML files.
- Relative CA-bundle path resolution without filesystem validation.
- Sanitized diagnostics containing no credential values.
- `.env` loading before mocked boto3 session construction.

All ordinary tests remain offline.
