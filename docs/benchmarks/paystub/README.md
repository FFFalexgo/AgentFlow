# Paystub policy-check benchmark

Integration test suite for the `benchmark/graph/paystub` (`paystub_standard`) policy graph over 51 paystub pages.

## Prerequisites

Live runs drive the graph's pre-run hook, which calls AWS Textract directly and uses the hook model for knowledge extraction. The benchmark config selects Nova 2 Lite for both the agent (`models.agent`) and the hook (`models.hook`); both values are `{ model = "...", alias = "..." }` from `config/agents.toml`. A hook model that must force a tool call can use a no-thinking alias, for example the `no_thinking` alias of Haiku 4.5 (`models.hook = { model = "global.anthropic.claude-haiku-4-5-20251001-v1:0", alias = "no_thinking" }`), so the forced tool choice is honored. If `models.hook` is omitted, the hook uses the `[role_defaults.hook]` model. Set these up once.

Knowledge extraction calls the hook model directly: `Hook.invoke_base_model(...)` forces the model to call `extract_paystub_fields`, a Pydantic schema that advertises every field as a required string (the hook model comes from `models.hook`, or the `[role_defaults.hook]` model when unset), and the masked page images are sent as base64 image blocks with the OCR/table prompt. A missing tool call, a non-string value, or missing fields is retried up to three times with 1s/2s backoff; the last attempt accepts still-missing fields as empty strings. Python normalizes the fields and returns the memory update. The hook's handle records attribution and usage for every attempt.

**1. Python dependencies.** The graph hook needs Amazon Textractor and Pillow on top of the project's dependencies:

```bash
.venv/bin/pip install amazon-textract-textractor Pillow
```

**2. AWS credentials and TLS in `.env`.** Loading the provider configuration also loads the repository `.env` into the environment, and every boto3 client, including the Textract client the hook builds itself, reads credentials from it. Put them in `.env`: the hook's Textract client does not read `config/aws.toml` and always uses region `us-east-1`. Bedrock and SageMaker models are resolved separately by the provider from `config/agents.toml` and `config/aws.toml`, and a missing credential fails when the first such model is resolved.

```dotenv
# AWS credentials for Textract and for Bedrock/SageMaker models
AWS_ACCESS_KEY_ID=<your-key>
AWS_SECRET_ACCESS_KEY=<your-secret>
AWS_SESSION_TOKEN=<token-if-temporary>

# Corporate root CA bundle so TLS to AWS is trusted behind SSL interception
AWS_CA_BUNDLE=/absolute/path/to/corp-ca-bundle.pem
```

With these in `.env` you do **not** need to export anything per run; `AWS_CA_BUNDLE` makes the clients trust your network's CA.

**3. Data mount.** The dataset JSON stores absolute paths on a mounted SMB share; mount the same share so each page's `masked_jpg`, `masked_tsv`, and `ground_truth` resolve.

## What one case is

One case is a single paystub page identified by a source task ID (`"1"`..`"51"`) in `benchmark/dataset/paystub/paystubs.json`. Each record carries absolute paths:

| Field | Role |
|---|---|
| `masked_jpg` | Masked page image — the page image the graph processes |
| `masked_tsv` | Masked OCR (`.tsv`) — the page's OCR |
| `ground_truth` | Per-check expected verdicts — scoring only, never sent to the graph |
| `masked_html`, `origin_jpg` | Retained for provenance; not sent to the graph |

## Input contract

The pre-run hook (`hooks/pre_hook.py:PreRunHook`) expects:

- **Request text** = a JSON control object: `{"result_dir": "<writable dir>"}`. The provider creates a per-case temporary directory and cleans it up on case close.
- **Documents** supplied as **filesystem paths** (not bytes). The hook reads each document's `source_path`, groups the image and `.tsv` OCR by filename stem into one page, runs AWS Textract on the image (populating `html_table`), and runs a hook-model knowledge extraction on the image + OCR (populating `document_fields`). The provider names them `page.jpg` and `page.tsv` so they share a stem.

Path-valued documents require the shared bridge to carry a `source_path`; `RequestDocumentSpec` accepts either inline `content` bytes or a `source_path`, and the AgentFlow adapter passes path-valued documents as ephemeral (non-retained) so their metadata exposes `source_path`.

### Privacy

Only masked evidence is ever supplied. The masked JPG is the single page image seen by Textract, the knowledge-extraction hook model, and (via derived memory) the graph nodes. The original image is never passed to the graph, so no unmasked content reaches any model.

## Scoring

Native metric: **binary case judgement**, modeled on the Smart Dispute benchmark's scoring. Each graph node emits an enforced `structured_result` of shape `{"verification": {...}, "rule": ...}`; the provider reads each node's last completed `structured_result` from the executor history and reduces its `verification` to a single verdict, comparing it to the same reduction of the ground-truth `verification`.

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
| `numerical_fields_check` | `Numerical_Fields` | valid iff no issue fields are listed (top-level `tolerated_cells` is ignored) |

A case's `score` is `1.0` only when **all** of the following hold — the same "correct case" shape as Smart Dispute, with no partial credit on the primary metric:

1. **`execution_completed`** — the run finished without crashing or aborting.
2. **`procedure_correct`** — every one of the 11 ground-truth checks actually produced a `structured_result` from some candidate node (no `checks_missing`).
3. **`outcome_correct`** — the document-level **suspicious/valid** conclusion matches ground truth, not each individual verdict. A paystub is flagged **suspicious** when any determinate (`true`/`false`) check verdict is false; it is **valid** only when every determinate verdict is true. A `null` verdict (the rule did not apply to this page, on either side) is neutral and does not affect the call. `ground_truth_suspicious`/`agent_suspicious` in `score_components` record each side's conclusion; `outcome_correct` is whether they match. An agent can disagree with ground truth about *which* check is wrong and still pass, as long as its overall call (suspicious vs. valid) is the same — `check_accuracy`/`per_check` remain the place to see per-check (and hallucinated-value) disagreement that this coarser outcome call does not catch.

Any other outcome — a missing node verdict, a wrong document-level call, or an incomplete run — scores `0.0`.

`check_accuracy` (`checks_correct / checks_total`) remains reported in `score_components` as a secondary diagnostic for triage and partial-progress tracking; it no longer drives the primary score. `Expected_Fields` is scored as a single check (all fields valid). Field-level agreement can be added later from the same `verification` data if finer signal is needed.

### Baseline agent

The AgentFlow path reports each check as a separate graph node's `structured_result`, keyed by node id; a `baseline` run has no graph nodes at all, so it cannot use that path. Instead, when `agents` includes `"baseline"`, `PaystubEvaluator.prepare()` builds a `baseline_prompt` that pairs an explicit JSON output contract with the same `policy.md` the graph nodes use, asking the model to emit one JSON object keyed directly by the 11 check names (each value shaped exactly like the corresponding `structured_result`, e.g. `{"Current_Base_Pay": {"verification": {"calculation": ..., "stated": ..., "valid": ...}}, ...}`). The provider recognizes a baseline run by the absence of a `history` artifact and parses that JSON straight from the agent's final output text (`baseline_structured_results`, tolerant of a surrounding markdown code fence) instead of reading node history. Unparseable or incomplete output scores every missing check as `checks_missing`, so it still fails `procedure_correct` rather than crashing.

## Run

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/paystub.toml --dry-run
.\.venv\Scripts\python.exe -m evaluator.cli --config benchmark/configs/paystub.toml --set "task_ids=['1']" --set max_retries=0
```

Omit `task_ids` to run all 51 pages. Select pages with `--set "task_ids=['3','7']"` or `--set "task_indices=[0,4]"` (indices refer to dataset order). The pre-run hook uses AWS Textract and the hook model, so AWS credentials are required for live runs. Change models with `--set "models.agent='ENTRY_KEY'"` and `--set "models.hook='ENTRY_KEY'"`, using entry keys from `config/agents.toml`; there is no `provider` option, since each entry sets its provider. Add `--set "agents=['baseline']"` (or `--set "agents=['agentflow','baseline']"` to run both) to also, or instead, run the policy-prompted plain-model baseline described above.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pytest benchmark/integrations/paystub/tests -q --show-capture=no
```

## Limitations

- Paystub files live on a mounted SMB share; a clean checkout must mount the same data for the absolute paths in the dataset JSON (including `masked_tsv`) to resolve.
- The verdict reducers follow the current node output schema and post-run hook assembly; update them if the graph's `structured_result` shape changes.
