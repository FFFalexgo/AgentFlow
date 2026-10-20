# Paystub policy-check benchmark

Integration test suite for the `benchmark/graph/paystub` (`paystub_standard`) policy graph over 51 paystub pages.

## Prerequisites

Live runs drive the graph's pre-run hook, which calls AWS Textract directly and uses the
executor-configured hook model (Bedrock or SageMaker, per `config/agents.toml`) for knowledge
extraction. Set these up once.

**1. Python dependencies.** The graph hook needs Amazon Textractor and Pillow on top of the project's dependencies:

```bash
.venv/bin/pip install amazon-textract-textractor Pillow
```

**2. AWS credentials, region, and TLS in `.env`.** The `aws` provider loads the repository `.env`
early (via `load_dotenv`), and every boto3 client — including the Textract client the hook builds
itself — reads these from the environment. Put them in `.env`, not only `config/aws.toml`: the
hook's Textract client constructs a bare `AWSSettings()`, so it does not read `aws.toml`, but it
does inherit the environment variables `.env` sets. The hook model (Bedrock/SageMaker) is resolved
separately by the executor from `config/agents.toml` and `config/aws.toml`.

```dotenv
# AWS credentials for Textract (and Bedrock/SageMaker, if not already covered by aws.toml)
AWS_ACCESS_KEY_ID=<your-key>
AWS_SECRET_ACCESS_KEY=<your-secret>
AWS_SESSION_TOKEN=<token-if-temporary>

# Region for the hook's Textract client (the bare AWSSettings() has none)
AWS_DEFAULT_REGION=us-east-1

# Corporate root CA bundle so TLS to AWS is trusted behind SSL interception
AWS_CA_BUNDLE=/absolute/path/to/corp-ca-bundle.pem
```

With these in `.env` you do **not** need to export anything per run: `AWS_DEFAULT_REGION` gives the
hook's Textract client a region, and `AWS_CA_BUNDLE` makes it trust your network's CA.

**3. Data mount.** The dataset JSON stores absolute paths on a mounted SMB share; mount the same
share so each page's `masked_jpg`, `masked_tsv`, and `ground_truth` resolve.

## What one case is

One case is a single paystub page identified by a source task ID (`"1"`..`"51"`) in
`benchmark/dataset/paystub/paystubs.json`. Each record carries absolute paths:

| Field | Role |
|---|---|
| `masked_jpg` | Masked page image — the page image the graph processes |
| `masked_tsv` | Masked OCR (`.tsv`) — the page's OCR |
| `ground_truth` | Per-check expected verdicts — scoring only, never sent to the graph |
| `masked_html`, `origin_jpg` | Retained for provenance; not sent to the graph |

## Input contract

The pre-run hook (`hooks/pre_hook.py:PreRunHook`) expects:

- **Request text** = a JSON control object: `{"result_dir": "<writable dir>"}`. The provider
  creates a per-case temporary directory and cleans it up on case close.
- **Documents** supplied as **filesystem paths** (not bytes). The hook reads each document's
  `source_path`, groups the image and `.tsv` OCR by filename stem into one page, runs AWS
  Textract on the image (populating `html_table`), and runs a Bedrock knowledge-extraction on
  the image + OCR (populating `document_fields`). The provider names them `page.jpg` and
  `page.tsv` so they share a stem.

Path-valued documents require the shared bridge to carry a `source_path`; `RequestDocumentSpec`
accepts either inline `content` bytes or a `source_path`, and the AgentFlow adapter passes
path-valued documents as ephemeral (non-retained) so their metadata exposes `source_path`.

### Privacy

Only masked evidence is ever supplied. The masked JPG is the single page image seen by Textract,
the Bedrock knowledge-extraction LLM, and (via derived memory) the graph nodes. The original
image is never passed to the graph, so no unmasked content reaches any model.

## Scoring

Native metric: **per-check valid/invalid agreement**. Each graph node emits an enforced
`structured_result` of shape `{"verification": {...}, "rule": ...}`; the provider reads each
node's last completed `structured_result` from the executor history and reduces its
`verification` to a single verdict, comparing it to the same reduction of the ground-truth
`verification`.

| Graph node | Ground-truth check | Verdict reduction |
|---|---|---|
| `current_base_pay_check` | `Current_Base_Pay` | `verification.valid` |
| `current_gross_pay_check` | `Current_Gross_Pay` | `verification.valid` |
| `ytd_gross_pay_check` | `YTD_Gross_Pay` | `verification.valid` |
| `current_total_deductions_check` | `Current_Total_Deductions` | `verification.valid` |
| `ytd_total_deductions_check` | `YTD_Total_Deductions` | `verification.valid` |
| `current_net_pay_check` | `Current_Net_Pay` | `verification.valid` |
| `ytd_net_pay_calc` / `ytd_net_pay_skip` | `YTD_Net_Pay` | `verification.valid` |
| `ei_check` | `EI` | `verification.EI.valid` |
| `cpp_check` | `CPP` | all plan `valid` flags (CPP/CPP2/QPP/…) |
| `expected_fields_check` | `Expected_Fields` | all per-field `valid` flags |
| `numerical_fields_check` | `Numerical_Fields` | valid iff no issue fields are listed |

- `score` = `checks_correct / checks_total`, where `checks_total` is every check the graph emits
  (11), including ones the ground truth skips (`valid: null`). A missing node verdict counts as
  wrong (reported as `checks_missing`). A ground-truth skip counts as correct only when the agent
  also skips (`valid: null`) with matching (blank) values; producing any other verdict — or
  determining a value when the ground truth explicitly skipped — counts as wrong.
- `check_accuracy` (the progress metric) equals `score` on the normalized 0–1 scale.
- `Expected_Fields` is scored as a single check (all fields valid). Field-level agreement can be
  added later from the same `verification` data if finer signal is needed.

## Run

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/paystub.toml --dry-run
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/paystub.toml --set "task_ids=['1']" --set max_retries=0
```

Omit `task_ids` to run all 51 pages. Select pages with `--set "task_ids=['3','7']"` or
`--set "task_indices=[0,4]"` (indices refer to dataset order). The pre-run hook uses AWS Textract
and Bedrock, so the `aws` provider and credentials are required for live runs.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest benchmark/integrations/paystub/tests -q --show-capture=no
```

## Limitations

- Paystub files live on a mounted SMB share; a clean checkout must mount the same data for the
  absolute paths in the dataset JSON (including `masked_tsv`) to resolve.
- The verdict reducers follow the current node output schema and post-run hook assembly; update
  them if the graph's `structured_result` shape changes.
