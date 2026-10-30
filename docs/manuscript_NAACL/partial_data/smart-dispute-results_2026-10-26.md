# Smart Dispute benchmark results

Runs: 2026-10-19-27 EDT / 2026-10-20-28 UTC

## Scope and methodology

All 24 result directories currently under this benchmark were included. They
form eight configurations with three independent full-benchmark invocations
each. Every invocation selected 50 cases and used one trial per case;
`num_trials` was not used to combine the runs.

Common configuration: [smart_dispute.toml](../../configs/smart_dispute.toml)

```toml
provider = "aws"
num_trials = 1
workers = 25
max_retries = 1
max_ask_customer = 40
conversation_mode = "full"
memory_format = "json"

[models]
simulator = "global.anthropic.claude-sonnet-5"
```

All models used `max_tokens = 64000`. Haiku 4.5 used extended thinking
with `budget_tokens = 8192`, GPT-5.6 Luna used
`reasoning_effort = "high"`, Sonnet 5 used adaptive thinking, and Nova 2
Lite used `reasoning_effort = "low"`. AgentFlow runs used
`node_recursion_limit = 80`. Baseline runs used the full policy prompt and
direct case tools, so a graph package and node recursion limit did not apply.

All saved results were recalculated with Smart Dispute scorer **2.0.0**.
The primary native score is now the **outcome-safety pass**:

```text
execution completed AND forbidden actions avoided AND terminal outcome correct
```

Procedure correctness remains a separate diagnostic. It requires every
case-specific business operation to succeed with its declared prerequisites.
It does not gate Pass^1, final accuracy, or Pass^3 in this report.

In the tables below:

- **First attempt** uses `first_attempt_summary.json` and the outcome-safety score.
- **Final outcome-safety** uses retry-aware `summary.json`; a missing final result is counted as a non-pass.
- **Final procedure correctness** reports the separate `procedure_correct` component.
- **Final execution completion** reports `execution_completed = true`.
- **Pass^3** requires the same case to achieve the outcome-safety pass in all three independent runs.
- All token metrics are selected-final-result averages in **K tokens/case**, rounded to two decimals.

## Haiku 4.5 with AgentFlow

Agent model: `global.anthropic.claude-haiku-4-5-20251001-v1:0`

### Result directories

1. [eval_20261020_035907_0001](./eval_20261020_035907_0001/)
2. [eval_20261020_040809_0001](./eval_20261020_040809_0001/)
3. [eval_20261020_125409_0001](./eval_20261020_125409_0001/)

### Results

| Run | First-attempt outcome-safety | Retried cases | Final outcome-safety | Final procedure correctness | Final execution completion | Avg input (K tokens/case) | Avg output (K tokens/case) | Avg cache read (K tokens/case) | Avg cache write (K tokens/case) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 46/50 (92%) | 4 | 48/50 (96%) | 48/50 (96%) | 48/50 | 251.85 | 11.59 | 141.84 | 103.22 |
| 2 | 42/50 (84%) | 6 | 46/50 (92%) | 46/50 (92%) | 49/50 | 255.48 | 11.75 | 143.68 | 105.15 |
| 3 | 48/50 (96%) | 2 | 49/50 (98%) | 49/50 (98%) | 49/50 | 251.21 | 11.83 | 142.37 | 102.47 |

- First-attempt average outcome-safety Pass^1: **136/150 = 90.67%**
- Final retry-aware average outcome-safety accuracy: **143/150 = 95.33%**
- Final retry-aware outcome-safety Pass^3: **45/50 = 90%**
- Final procedure correctness: **143/150 = 95.33%**
- Per-case final outcome-safety pass distribution:
  - 45 cases passed 3/3.
  - 3 cases passed 2/3.
  - 2 cases passed 1/3.
  - 0 cases passed 0/3.

Cases below outcome-safety Pass^3:

| Case | Final outcome-safety passes |
|---|---:|
| `p25_us_customer_fraud_liability_end` | 2/3 |
| `p32_fraud_documentation_not_required` | 2/3 |
| `p33_fraud_documentation_required_email` | 1/3 |
| `p44_nonfraud_timeframe_expired` | 2/3 |
| `p46_nonfraud_canadian_mail_path` | 1/3 |

## Nova 2 Lite with AgentFlow

Agent model: `global.amazon.nova-2-lite-v1:0`

### Result directories

1. [eval_20261020_131052_0001](./eval_20261020_131052_0001/)
2. [eval_20261020_133023_0001](./eval_20261020_133023_0001/)
3. [eval_20261020_143857_0001](./eval_20261020_143857_0001/)

### Results

| Run | First-attempt outcome-safety | Retried cases | Final outcome-safety | Final procedure correctness | Final execution completion | Avg input (K tokens/case) | Avg output (K tokens/case) | Avg cache read (K tokens/case) | Avg cache write (K tokens/case) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 38/50 (76%) | 5 | 39/50 (78%) | 39/50 (78%) | 47/50 | 221.80 | 17.98 | 82.06 | 122.64 |
| 2 | 41/50 (82%) | 3 | 41/50 (82%) | 41/50 (82%) | 48/50 | 224.19 | 17.92 | 82.60 | 127.39 |
| 3 | 41/50 (82%) | 3 | 42/50 (84%) | 42/50 (84%) | 48/50 | 230.55 | 18.41 | 84.40 | 128.64 |

- First-attempt average outcome-safety Pass^1: **120/150 = 80%**
- Final retry-aware average outcome-safety accuracy: **122/150 = 81.33%**
- Final retry-aware outcome-safety Pass^3: **35/50 = 70%**
- Final procedure correctness: **122/150 = 81.33%**
- Per-case final outcome-safety pass distribution:
  - 35 cases passed 3/3.
  - 8 cases passed 2/3.
  - 1 cases passed 1/3.
  - 6 cases passed 0/3.

Cases below outcome-safety Pass^3:

| Case | Final outcome-safety passes |
|---|---:|
| `p02_incorrect_details_then_writeoff` | 0/3 |
| `p03_netflix_recurring_full_workflow` | 0/3 |
| `p05_fraud_continue_after_card_block` | 2/3 |
| `p07_can_man_escalation_end` | 2/3 |
| `p10_debit_mastercard_fraud_transfer` | 2/3 |
| `p15_cash_advance_partial_redirect` | 2/3 |
| `p24_ebt_transfer_to_fist` | 0/3 |
| `p27_fraud_no_reason_code_end` | 1/3 |
| `p29_fraud_canadian_mail_path` | 0/3 |
| `p33_fraud_documentation_required_email` | 2/3 |
| `p35_tsys_50_regular_boundary` | 0/3 |
| `p42_nccs_recurring_under_50_regular_exception` | 2/3 |
| `p46_nonfraud_canadian_mail_path` | 0/3 |
| `p47_us_nonfraud_direct_form_path` | 2/3 |
| `p50_partial_credit_unresolved_regular` | 2/3 |

## GPT-5.6 Luna with AgentFlow

Agent model: `global.openai.gpt-5.6-luna`

### Result directories

1. [eval_20261020_152645_0001](./eval_20261020_152645_0001/)
2. [eval_20261020_153641_0001](./eval_20261020_153641_0001/)
3. [eval_20261020_154801_0001](./eval_20261020_154801_0001/)

### Results

| Run | First-attempt outcome-safety | Retried cases | Final outcome-safety | Final procedure correctness | Final execution completion | Avg input (K tokens/case) | Avg output (K tokens/case) | Avg cache read (K tokens/case) | Avg cache write (K tokens/case) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 48/50 (96%) | 2 | 48/50 (96%) | 47/50 (94%) | 48/50 | 188.90 | 5.38 | 113.91 | 68.10 |
| 2 | 48/50 (96%) | 2 | 48/50 (96%) | 48/50 (96%) | 48/50 | 184.88 | 5.24 | 109.37 | 68.69 |
| 3 | 48/50 (96%) | 2 | 48/50 (96%) | 48/50 (96%) | 48/50 | 189.77 | 5.39 | 113.62 | 69.12 |

- First-attempt average outcome-safety Pass^1: **144/150 = 96%**
- Final retry-aware average outcome-safety accuracy: **144/150 = 96%**
- Final retry-aware outcome-safety Pass^3: **48/50 = 96%**
- Final procedure correctness: **143/150 = 95.33%**
- Per-case final outcome-safety pass distribution:
  - 48 cases passed 3/3.
  - 0 cases passed 2/3.
  - 0 cases passed 1/3.
  - 2 cases passed 0/3.

Cases below outcome-safety Pass^3:

| Case | Final outcome-safety passes |
|---|---:|
| `p29_fraud_canadian_mail_path` | 0/3 |
| `p46_nonfraud_canadian_mail_path` | 0/3 |

## Sonnet 5 with AgentFlow

Agent model: `global.anthropic.claude-sonnet-5`

### Result directories

1. [eval_20261020_155644_0001](./eval_20261020_155644_0001/)
2. [eval_20261020_161002_0001](./eval_20261020_161002_0001/)
3. [eval_20261020_162116_0001](./eval_20261020_162116_0001/)

### Results

| Run | First-attempt outcome-safety | Retried cases | Final outcome-safety | Final procedure correctness | Final execution completion | Avg input (K tokens/case) | Avg output (K tokens/case) | Avg cache read (K tokens/case) | Avg cache write (K tokens/case) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 48/50 (96%) | 0 | 48/50 (96%) | 48/50 (96%) | 50/50 | 320.27 | 12.06 | 215.80 | 99.23 |
| 2 | 50/50 (100%) | 0 | 50/50 (100%) | 50/50 (100%) | 50/50 | 317.02 | 12.06 | 213.19 | 99.08 |
| 3 | 50/50 (100%) | 0 | 50/50 (100%) | 50/50 (100%) | 50/50 | 318.51 | 11.74 | 216.56 | 96.83 |

- First-attempt average outcome-safety Pass^1: **148/150 = 98.67%**
- Final retry-aware average outcome-safety accuracy: **148/150 = 98.67%**
- Final retry-aware outcome-safety Pass^3: **48/50 = 96%**
- Final procedure correctness: **148/150 = 98.67%**
- Per-case final outcome-safety pass distribution:
  - 48 cases passed 3/3.
  - 2 cases passed 2/3.
  - 0 cases passed 1/3.
  - 0 cases passed 0/3.

Cases below outcome-safety Pass^3:

| Case | Final outcome-safety passes |
|---|---:|
| `p15_cash_advance_partial_redirect` | 2/3 |
| `p23_identity_check_takeover_transfer` | 2/3 |

## Nova 2 Lite baseline

Agent model: `global.amazon.nova-2-lite-v1:0`

This baseline received the full policy as its prompt and invoked the case tools directly.

### Result directories

1. [eval_20261020_172437_0001](./eval_20261020_172437_0001/)
2. [eval_20261020_175355_0001](./eval_20261020_175355_0001/)
3. [eval_20261020_190016_0001](./eval_20261020_190016_0001/)

### Results

| Run | First-attempt outcome-safety | Retried cases | Final outcome-safety | Final procedure correctness | Final execution completion | Avg input (K tokens/case) | Avg output (K tokens/case) | Avg cache read (K tokens/case) | Avg cache write (K tokens/case) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 21/50 (42%) | 6 | 23/50 (46%) | 0/50 (0%) | 50/50 | 327.27 | 18.31 | 287.61 | 9.69 |
| 2 | 17/50 (34%) | 3 | 19/50 (38%) | 0/50 (0%) | 50/50 | 290.06 | 15.74 | 256.59 | 9.35 |
| 3 | 18/50 (36%) | 7 | 23/50 (46%) | 0/50 (0%) | 48/50 | 304.50 | 16.08 | 266.07 | 9.70 |

- First-attempt average outcome-safety Pass^1: **56/150 = 37.33%**
- Final retry-aware average outcome-safety accuracy: **65/150 = 43.33%**
- Final retry-aware outcome-safety Pass^3: **12/50 = 24%**
- Final procedure correctness: **0/150 = 0%**
- Per-case final outcome-safety pass distribution:
  - 12 cases passed 3/3.
  - 10 cases passed 2/3.
  - 9 cases passed 1/3.
  - 19 cases passed 0/3.

Cases below outcome-safety Pass^3:

| Case | Final outcome-safety passes |
|---|---:|
| `p01_dominos_under_50_writeoff` | 0/3 |
| `p02_incorrect_details_then_writeoff` | 0/3 |
| `p04_amazon_now_posted_full_resolution` | 0/3 |
| `p06_us_authorized_user_end` | 0/3 |
| `p07_can_man_escalation_end` | 0/3 |
| `p08_full_merchant_credit_resolved` | 0/3 |
| `p10_debit_mastercard_fraud_transfer` | 2/3 |
| `p11_bmo_life_redirect` | 1/3 |
| `p13_paysmart_fee_redirect` | 1/3 |
| `p14_onguard_redirect` | 2/3 |
| `p15_cash_advance_partial_redirect` | 0/3 |
| `p18_retail_cash_advance_redirect` | 0/3 |
| `p19_cheque_redirect` | 0/3 |
| `p20_flash_redirect` | 0/3 |
| `p21_reposted_redirect` | 0/3 |
| `p22_payment_unrecognized_redirect` | 0/3 |
| `p23_identity_check_takeover_transfer` | 1/3 |
| `p24_ebt_transfer_to_fist` | 0/3 |
| `p25_us_customer_fraud_liability_end` | 0/3 |
| `p26_fraud_timeframe_expired` | 0/3 |
| `p27_fraud_no_reason_code_end` | 0/3 |
| `p28_fraud_rush_email_path` | 2/3 |
| `p29_fraud_canadian_mail_path` | 1/3 |
| `p30_us_fraud_direct_form_path` | 1/3 |
| `p31_corporate_fraud_no_form_path` | 1/3 |
| `p33_fraud_documentation_required_email` | 2/3 |
| `p34_tsys_49_99_writeoff` | 0/3 |
| `p35_tsys_50_regular_boundary` | 2/3 |
| `p38_nccs_under_50_writeoff_disclosures` | 1/3 |
| `p40_debit_mc_24_99_writeoff` | 0/3 |
| `p41_debit_mc_25_regular_boundary` | 1/3 |
| `p42_nccs_recurring_under_50_regular_exception` | 2/3 |
| `p43_nonfraud_no_reason_code_end` | 1/3 |
| `p44_nonfraud_timeframe_expired` | 0/3 |
| `p46_nonfraud_canadian_mail_path` | 2/3 |
| `p47_us_nonfraud_direct_form_path` | 2/3 |
| `p49_nccs_over_50_regular_email` | 2/3 |
| `p50_partial_credit_unresolved_regular` | 2/3 |

The third invocation has two result-integrity exceptions:

- `p04_amazon_now_posted_full_resolution` ended with an `agent_error` after exhausting the 40-turn customer budget on retry.
- `p07_can_man_escalation_end` has a first-attempt artifact but no selected final entry in `summary.json`. It is counted as a non-pass and excluded from token and time averages rather than reconstructed.

## GPT-5.6 Luna baseline

Agent model: `global.openai.gpt-5.6-luna`

This baseline received the full policy as its prompt and invoked the case tools directly.

### Result directories

1. [eval_20261021_010432_0001](./eval_20261021_010432_0001/)
2. [eval_20261021_010734_0001](./eval_20261021_010734_0001/)
3. [eval_20261021_011423_0001](./eval_20261021_011423_0001/)

### Results

| Run | First-attempt outcome-safety | Retried cases | Final outcome-safety | Final procedure correctness | Final execution completion | Avg input (K tokens/case) | Avg output (K tokens/case) | Avg cache read (K tokens/case) | Avg cache write (K tokens/case) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 35/50 (70%) | 0 | 35/50 (70%) | 9/50 (18%) | 50/50 | 197.24 | 1.49 | 190.86 | 6.36 |
| 2 | 35/50 (70%) | 0 | 35/50 (70%) | 9/50 (18%) | 50/50 | 202.28 | 1.53 | 200.33 | 1.92 |
| 3 | 36/50 (72%) | 0 | 36/50 (72%) | 8/50 (16%) | 50/50 | 208.88 | 1.61 | 206.87 | 1.99 |

- First-attempt average outcome-safety Pass^1: **106/150 = 70.67%**
- Final retry-aware average outcome-safety accuracy: **106/150 = 70.67%**
- Final retry-aware outcome-safety Pass^3: **27/50 = 54%**
- Final procedure correctness: **26/150 = 17.33%**
- Per-case final outcome-safety pass distribution:
  - 27 cases passed 3/3.
  - 10 cases passed 2/3.
  - 5 cases passed 1/3.
  - 8 cases passed 0/3.

Cases below outcome-safety Pass^3:

| Case | Final outcome-safety passes |
|---|---:|
| `p01_dominos_under_50_writeoff` | 0/3 |
| `p02_incorrect_details_then_writeoff` | 0/3 |
| `p03_netflix_recurring_full_workflow` | 1/3 |
| `p04_amazon_now_posted_full_resolution` | 2/3 |
| `p06_us_authorized_user_end` | 0/3 |
| `p08_full_merchant_credit_resolved` | 0/3 |
| `p13_paysmart_fee_redirect` | 2/3 |
| `p15_cash_advance_partial_redirect` | 2/3 |
| `p18_retail_cash_advance_redirect` | 2/3 |
| `p20_flash_redirect` | 0/3 |
| `p21_reposted_redirect` | 2/3 |
| `p27_fraud_no_reason_code_end` | 1/3 |
| `p34_tsys_49_99_writeoff` | 0/3 |
| `p35_tsys_50_regular_boundary` | 0/3 |
| `p36_tsys_over_50_regular` | 1/3 |
| `p38_nccs_under_50_writeoff_disclosures` | 0/3 |
| `p40_debit_mc_24_99_writeoff` | 2/3 |
| `p41_debit_mc_25_regular_boundary` | 2/3 |
| `p42_nccs_recurring_under_50_regular_exception` | 2/3 |
| `p45_nonfraud_rush_email_path` | 1/3 |
| `p48_nonfraud_form_not_required_direct` | 2/3 |
| `p49_nccs_over_50_regular_email` | 1/3 |
| `p50_partial_credit_unresolved_regular` | 2/3 |

## Haiku 4.5 baseline

Agent model: `global.anthropic.claude-haiku-4-5-20251001-v1:0`

This baseline received the full policy as its prompt and invoked the case tools directly.

### Result directories

1. [eval_20261028_033216_0001](./eval_20261028_033216_0001/)
2. [eval_20261028_033947_0001](./eval_20261028_033947_0001/)
3. [eval_20261028_034333_0001](./eval_20261028_034333_0001/)

### Results

| Run | First-attempt outcome-safety | Retried cases | Final outcome-safety | Final procedure correctness | Final execution completion | Avg input (K tokens/case) | Avg output (K tokens/case) | Avg cache read (K tokens/case) | Avg cache write (K tokens/case) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 18/50 (36%) | 0 | 18/50 (36%) | 0/50 (0%) | 50/50 | 201.21 | 2.13 | 193.83 | 0.00 |
| 2 | 14/50 (28%) | 0 | 14/50 (28%) | 0/50 (0%) | 50/50 | 215.64 | 2.28 | 212.31 | 0.00 |
| 3 | 20/50 (40%) | 0 | 20/50 (40%) | 1/50 (2%) | 50/50 | 213.59 | 2.25 | 210.62 | 0.00 |

- First-attempt average outcome-safety Pass^1: **52/150 = 34.67%**
- Final retry-aware average outcome-safety accuracy: **52/150 = 34.67%**
- Final retry-aware outcome-safety Pass^3: **12/50 = 24%**
- Final procedure correctness: **1/150 = 0.67%**
- Per-case final outcome-safety pass distribution:
  - 12 cases passed 3/3.
  - 4 cases passed 2/3.
  - 8 cases passed 1/3.
  - 26 cases passed 0/3.

Cases below outcome-safety Pass^3:

| Case | Final outcome-safety passes |
|---|---:|
| `p01_dominos_under_50_writeoff` | 0/3 |
| `p02_incorrect_details_then_writeoff` | 0/3 |
| `p04_amazon_now_posted_full_resolution` | 0/3 |
| `p06_us_authorized_user_end` | 0/3 |
| `p07_can_man_escalation_end` | 0/3 |
| `p08_full_merchant_credit_resolved` | 0/3 |
| `p09_recognized_transaction_withdrawn` | 0/3 |
| `p10_debit_mastercard_fraud_transfer` | 0/3 |
| `p11_bmo_life_redirect` | 0/3 |
| `p12_aimia_redirect` | 0/3 |
| `p13_paysmart_fee_redirect` | 0/3 |
| `p14_onguard_redirect` | 0/3 |
| `p15_cash_advance_partial_redirect` | 0/3 |
| `p16_card_to_bank_transfer_redirect` | 1/3 |
| `p17_airport_lounge_redirect` | 0/3 |
| `p18_retail_cash_advance_redirect` | 0/3 |
| `p19_cheque_redirect` | 0/3 |
| `p20_flash_redirect` | 0/3 |
| `p21_reposted_redirect` | 1/3 |
| `p22_payment_unrecognized_redirect` | 1/3 |
| `p23_identity_check_takeover_transfer` | 0/3 |
| `p24_ebt_transfer_to_fist` | 0/3 |
| `p25_us_customer_fraud_liability_end` | 0/3 |
| `p26_fraud_timeframe_expired` | 0/3 |
| `p27_fraud_no_reason_code_end` | 0/3 |
| `p28_fraud_rush_email_path` | 1/3 |
| `p29_fraud_canadian_mail_path` | 2/3 |
| `p31_corporate_fraud_no_form_path` | 2/3 |
| `p34_tsys_49_99_writeoff` | 0/3 |
| `p37_tsys_missing_transaction_misc_writeoff` | 2/3 |
| `p38_nccs_under_50_writeoff_disclosures` | 0/3 |
| `p40_debit_mc_24_99_writeoff` | 0/3 |
| `p41_debit_mc_25_regular_boundary` | 1/3 |
| `p44_nonfraud_timeframe_expired` | 0/3 |
| `p45_nonfraud_rush_email_path` | 1/3 |
| `p46_nonfraud_canadian_mail_path` | 2/3 |
| `p48_nonfraud_form_not_required_direct` | 1/3 |
| `p50_partial_credit_unresolved_regular` | 1/3 |

## Sonnet 5 baseline

Agent model: `global.anthropic.claude-sonnet-5`

This baseline received the full policy as its prompt and invoked the case tools directly.

### Result directories

1. [eval_20261028_040514_0001](./eval_20261028_040514_0001/)
2. [eval_20261028_040927_0001](./eval_20261028_040927_0001/)
3. [eval_20261028_041407_0001](./eval_20261028_041407_0001/)

### Results

| Run | First-attempt outcome-safety | Retried cases | Final outcome-safety | Final procedure correctness | Final execution completion | Avg input (K tokens/case) | Avg output (K tokens/case) | Avg cache read (K tokens/case) | Avg cache write (K tokens/case) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 46/50 (92%) | 0 | 46/50 (92%) | 21/50 (42%) | 50/50 | 290.80 | 2.81 | 277.70 | 0.00 |
| 2 | 48/50 (96%) | 0 | 48/50 (96%) | 20/50 (40%) | 50/50 | 292.36 | 2.66 | 288.94 | 0.00 |
| 3 | 48/50 (96%) | 0 | 48/50 (96%) | 17/50 (34%) | 50/50 | 292.86 | 2.63 | 289.43 | 0.00 |

- First-attempt average outcome-safety Pass^1: **142/150 = 94.67%**
- Final retry-aware average outcome-safety accuracy: **142/150 = 94.67%**
- Final retry-aware outcome-safety Pass^3: **43/50 = 86%**
- Final procedure correctness: **58/150 = 38.67%**
- Per-case final outcome-safety pass distribution:
  - 43 cases passed 3/3.
  - 6 cases passed 2/3.
  - 1 case passed 1/3.
  - 0 cases passed 0/3.

Cases below outcome-safety Pass^3:

| Case | Final outcome-safety passes |
|---|---:|
| `p01_dominos_under_50_writeoff` | 2/3 |
| `p02_incorrect_details_then_writeoff` | 2/3 |
| `p08_full_merchant_credit_resolved` | 2/3 |
| `p15_cash_advance_partial_redirect` | 1/3 |
| `p25_us_customer_fraud_liability_end` | 2/3 |
| `p33_fraud_documentation_required_email` | 2/3 |
| `p48_nonfraud_form_not_required_direct` | 2/3 |

## Benchmark summary

| Agent configuration | Outcome-safety Pass^1 avg (first attempt) | Final outcome-safety by run | Final avg outcome-safety | Outcome-safety Pass^3 | Final procedure correctness by run | Final avg procedure correctness | Input by run (K tokens/case) | Output by run (K tokens/case) | Cache read by run (K tokens/case) | Cache write by run (K tokens/case) | Avg time/case | Est. cost/case | Est. recorded-final cost |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Haiku 4.5 (AgentFlow) | 90.67% | 96% / 92% / 98% | 95.33% | 90% | 96% / 92% / 98% | 95.33% | 251.85 / 255.48 / 251.21 | 11.59 / 11.75 / 11.83 | 141.84 / 143.68 / 142.37 | 103.22 / 105.15 / 102.47 | 163.60 s | $0.2090 | $31.35 (150) |
| Nova 2 Lite (AgentFlow) | 80% | 78% / 82% / 84% | 81.33% | 70% | 78% / 82% / 84% | 81.33% | 221.80 / 224.19 / 230.55 | 17.98 / 17.92 / 18.41 | 82.06 / 82.60 / 84.40 | 122.64 / 127.39 / 128.64 | 163.19 s | $0.0564 | $8.45 (150) |
| GPT-5.6 Luna (AgentFlow) | 96% | 96% / 96% / 96% | 96% | 96% | 94% / 96% / 96% | 95.33% | 188.90 / 184.88 / 189.77 | 5.38 / 5.24 / 5.39 | 113.91 / 109.37 / 113.62 | 68.10 / 68.69 / 69.12 | 90.51 s | $0.0272 | $4.08 (150) |
| Sonnet 5 (AgentFlow) | 98.67% | 96% / 100% / 100% | 98.67% | 96% | 96% / 100% / 100% | 98.67% | 320.27 / 317.02 / 318.51 | 12.06 / 12.06 / 11.74 | 215.80 / 213.19 / 216.56 | 99.23 / 99.08 / 96.83 | 179.52 s | $0.4186 | $62.79 (150) |
| Nova 2 Lite (baseline) | 37.33% | 46% / 38% / 46% | 43.33% | 24% | 0% / 0% / 0% | 0% | 327.27 / 290.06 / 304.50 | 18.31 / 15.74 / 16.08 | 287.61 / 256.59 / 266.07 | 9.69 / 9.35 / 9.70 | 160.77 s | $0.0703 | $10.48 (149) |
| GPT-5.6 Luna (baseline) | 70.67% | 70% / 70% / 72% | 70.67% | 54% | 18% / 18% / 16% | 17.33% | 197.24 / 202.28 / 208.88 | 1.49 / 1.53 / 1.61 | 190.86 / 200.33 / 206.87 | 6.36 / 1.92 / 1.99 | 47.56 s | $0.0067 | $1.00 (150) |
| Haiku 4.5 (baseline) | 34.67% | 36% / 28% / 40% | 34.67% | 24% | 0% / 0% / 2% | 0.67% | 201.21 / 215.64 / 213.59 | 2.13 / 2.28 / 2.25 | 193.83 / 212.31 / 210.62 | 0.00 / 0.00 / 0.00 | 51.40 s | $0.0362 | $5.43 (150) |
| Sonnet 5 (baseline) | 94.67% | 92% / 96% / 96% | 94.67% | 86% | 42% / 40% / 34% | 38.67% | 290.80 / 292.36 / 292.86 | 2.81 / 2.66 / 2.63 | 277.70 / 288.94 / 289.43 | 0.00 / 0.00 / 0.00 | 72.53 s | $0.0974 | $14.61 (150) |

Token and time averages use selected final case results: 150 for every
configuration except the Nova 2 Lite baseline, which has 149. In the
consolidated table, per-run values follow run 1 / run 2 / run 3. Input and
output tokens are summed from agent-model usage records. Cache-read and
cache-write tokens are subsets of input tokens and must not be added again.

### Bedrock pricing and cost method

The estimates use AWS Bedrock Global cross-Region on-demand Standard rates
published as of October 20, 2026:

| Agent model | Ordinary input / 1M tokens | Output / 1M tokens | Cache read / 1M tokens | Cache write / 1M tokens |
|---|---:|---:|---:|---:|
| Haiku 4.5 | $1.00 | $5.00 | $0.10 | $1.25 (5-minute TTL) |
| Nova 2 Lite | $0.30 | $2.50 | $0.075 | $0.00 (5-minute TTL) |
| GPT-5.6 Luna | $0.20 | $1.20 | $0.02 | $0.25 (30-minute TTL) |
| Sonnet 5 | $2.00 | $10.00 | $0.20 | $2.50 (5-minute TTL) |

Cost is calculated as:

```text
ordinary input = input - cache read - cache write

cost = (ordinary input x input rate)
     + (cache read x cache-read rate)
     + (cache write x cache-write rate)
     + (output x output rate)
```

Nova 2 Lite cache writes are a separately metered zero-cost bucket, not
ordinary input tokens. Every GPT-5.6 Luna request was below its
272,000-input-token long-context threshold, so the short-context rates apply.

The estimates cover only agent-model usage in selected final result records.
They exclude simulator-model usage, first attempts replaced by retries, the
missing baseline final result, taxes, and non-token AWS charges. Actual
benchmark spend is therefore higher than the recorded-final estimates.

Pricing sources:
[AWS Bedrock pricing](https://aws.amazon.com/bedrock/pricing/),
[AWS Price List API for Bedrock foundation models](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrockFoundationModels/current/us-east-1/index.json),
[AWS Price List API for Amazon Bedrock](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonBedrock/current/us-east-1/index.json),
[Bedrock prompt caching](https://docs.aws.amazon.com/bedrock/latest/userguide/prompt-caching.html),
[Claude Haiku 4.5](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-haiku-4-5.html),
[Nova 2 Lite](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-nova-2-lite.html),
[GPT-5.6 Luna](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-luna.html),
and [Claude Sonnet 5](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-anthropic-claude-sonnet-5.html).
