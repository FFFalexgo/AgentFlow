---
policy_id: paystub-standard-0
policy_type: "Paystub Check"
version: 0.1.0
status: draft
owner: ""
last_updated: 2026-08-18
---

## 1. Detailed Description

This skill verifies a standard (non-government) Canadian paystub against fraud-detection rules. Fraudulent paystubs typically fail in at least one of these ways: arithmetic totals don't reconcile, required fields are missing, numeric cells contain text, or government deductions exceed statutory annual caps.

### Rule Inventory

| # | Output Key | Rule Type | Rule Description |
|---|-----------|-----------|-----------------|
| 1 | `Current_Base_Pay` | calc | The current base pay should equal rate * hours. |
| 2 | `Current_Gross_Pay` | calc | The current gross pay should equal the sum of all current earnings items. |
| 3 | `YTD_Gross_Pay` | calc | The YTD gross pay should equal the sum of all YTD earnings items. |
| 4 | `Current_Total_Deductions` | calc | The current total deductions should equal the sum of all current deduction items. |
| 5 | `YTD_Total_Deductions` | calc | The YTD total deductions should equal the sum of all YTD deduction items. |
| 6 | `Current_Net_Pay` | calc | The current net pay should equal current gross pay - all separately printed deduction category totals. |
| 7 | `YTD_Net_Pay` | calc | The YTD net pay should equal YTD gross pay - YTD total deductions. |
| 8 | `Expected_Fields` | non-calc | The expected fields must be present in the document. |
| 9 | `Numerical_Fields` | non-calc | All numerical fields have numerical values, not text. |
| 10 | `EI` | non-calc | YTD EI deductions should be within the annual limit if current EI deductions are 0. |
| 11 | `CPP` | non-calc | YTD CPP/CPP2/QPP deductions should be within the annual limit if current CPP/CPP2/QPP deductions are 0. |

> In every rule's output, the `rule` field must be substituted with the Rule Description from this table for the corresponding task key — do not paraphrase or modify the text.

> **Output keys are fixed.** Use the exact Output Key names and casing from this table — no more, no fewer, no variants.

> **No outcome field.** Rules §3–§13 are process steps that record findings; they do not route. Never include an `outcome` field in their results.

---

## 2. Calculation Rules (Shared Framework)

Rules §3–§9 are calculation rules. They share the following conventions.

### Shared output fields

Each calculation rule records:

- `calculation` — arithmetic expression formatted as `"<formula> = <computed_value>"`. Empty string `""` when skipped.
- `stated` — value printed on the document's own summary line. Empty string `""` when absent. **Never** re-derived from line items.
- `valid` — `true` when the calculation matches the stated value; `false` when mismatched; `null` when the stated value does not exist or the formula is empty (the rule is skipped).

> `verification` must contain only `calculation`, `stated`, `valid`, and `_sources`. Do not add `formula`, `calculated`, `calculated_value`, `stated_value`, or `computed`.

### Skip rules

A calculation rule is skipped (`valid: null`, `calculation: ""`, `stated: ""`) when:
- The stated value is absent from the document, **or**
- The formula is empty (required operands are missing or non-numerical).

### Ghost-zero handling

When all formula operands and the stated value are zero, the rule is resolved as `valid: null` with `calculation: ""`.

### Monetary value normalization

- *Working values* (passed to formulas): strip thousands-separator commas and ensure full decimal representation (`"52000"` → `"52000.00"`).
- *Source values*: record verbatim as they appear on the document — do **not** strip commas.

### Deduction exclusion list

The following are **not** earnings and must never be included in gross pay calculations: Federal Tax, Provincial Tax, CPP, CPP2, QPP, QPP2, EI, Union Dues, Pension Plan, Group Benefits, Garnishments, Taxable Benefits (TB), Advance Repayments. When a label is ambiguous, ask: does it *increase* the employee's gross pay? If not, exclude it.

### Bilingual support

Paystubs may be in English or French. Apply the same logic regardless of language. Key French equivalents:

| French label | English meaning |
|---|---|
| `Gains à ce jour` / `Gains date` | YTD Gross Pay — **never** YTD Net Pay |
| `Maladie` | Sick (ambiguous — evaluate in context) |
| `Rémunération régulière` | Regular Pay |
| `Salaire Brut` | Gross Salary |
| `Date de paiement` / `Date de chèque` | Pay Date |
| `Retenues totales` | Total Deductions |
| `Paie nette` | Net Pay |
| `Régime de retraite` / `Rentes` | Pension Plan (not an earnings item) |

---

## 3. Rule: Current_Base_Pay

### Normalization rules

1. The **stated** Current Base Pay (or Regular Pay) is the same value used for `Current_Regular_Pay` (§10) — the first matching row in order: Regular, Regular Pay, Regular Earnings, Regular Time, then another explicitly labeled pay type (Salary, Hourly Wage, Gross Salary, Commission, Overtime, Shift Premium, Bank Stat, Maternity Top-Up, Bonus, or similar). If that field is blank → skip the rule (no stated value exists to verify).
2. Identify the **hourly rate** and **hours worked** from that same earnings row.
3. Interpret the row's `Rate` column carefully: a value is a genuine hourly rate only when it is consistently repeated across the earnings table's `Rate` column for other rows. Never borrow a rate from a row when other rows show conflicting rates. A row or pay-frequency label merely containing the word "Rate" (e.g. "Monthly Regular Rate") is not a distinct `Rate` column.
4. If rate equals the stated Current Base Pay value exactly, ignore hours and use the rate value alone as an identity formula (`X = X`) — do not construct `1 * X = X` or derive the rate from the stated value.

### Validity rules

1. If a stated value exists (per Normalization rule 1) but hours or rate are missing, empty, non-numerical, or zero → skip the rule.
2. If rate is not unambiguously hourly (e.g. labelled Weekly, Bi-weekly, Semi-monthly, Monthly, Annual) and no identity match (Normalization rule 4) applies → skip the rule.
3. Calculate: `rate * hours`, or the identity formula when Normalization rule 4 applies. Compare to stated value.
   - If match → `valid: true`.
   - If mismatch → `valid: false`.

---

## 4. Rule: Current_Gross_Pay

### Normalization rules

1. Sum **current-period** earnings rows.
2. Include line items whose label indicates an **increase in pay** (e.g. Regular Pay, Overtime, Vacation Pay, Bonus, Commission, Shift Premium).
3. **Exclude** non-earnings items (see §2 Deduction exclusion list).
4. **Sick / Maladie items**: ambiguous — use context to decide whether to include, exclude, or subtract. If truly indeterminate, exclude the row.
5. Exclude any item with a non-numerical value.
6. When both `TOTAL EARNINGS` and `TOTAL GROSS` are printed, use `TOTAL GROSS` as the stated value and exclude Taxable Benefits (including `TXB`) from the items summed.
7. If the only earnings-related row is a single summary line (e.g. "Gross" / "Taxable Gross") with no itemized breakdown of individual earnings, treat that row's own current-period value as the sole earnings item: the calculation is an identity (`value = value`), `valid: true`. **Never** reconstruct gross pay from Net Pay and/or Total Deductions, even when the arithmetic happens to match.

### Validity rules

1. Read the **stated** Current Gross Pay from the document's own printed summary line. If absent → skip the rule.
2. If no valid earnings items remain and Normalization rule 7 does not apply (a rare case where the document prints a Current Gross Pay total but no summable earnings rows) → skip the rule; do not report a false mismatch.
3. Calculate: sum of all included current earnings items (or the identity formula from Normalization rule 7). Compare to stated value.
   - If match → `valid: true`.
   - If mismatch → `valid: false`.

---

## 5. Rule: YTD_Gross_Pay

Same logic as `Current_Gross_Pay` (§4), applied to the YTD column. Read the **stated** YTD Gross Pay from the document's own printed YTD summary line. If absent → skip the rule.

---

## 6. Rule: Current_Total_Deductions

### Normalization rules

1. A **qualifying total** is a current-period figure labeled Total Deductions, Payroll Deductions, Deductions, or Retenues totales. If none of those labels exists, accept a separate unlabeled subtotal row immediately after the final item in a Deductions or Withholdings section, even when its value equals the only item.
2. A named category subtotal — Taxes, Employee Taxes, Pre-Tax Deductions, Post-Tax Deductions, Benefits, or Adjustments to Net Pay — does **not** qualify as this total, even when it is the only deduction-like figure on the page. Items under Adjustments to Net Pay are outside this check entirely.
3. Include all current-period items in the **deductions/withholdings** section represented by the qualifying total. Exclude duplicate subtotal rows, non-numerical items, items outside that section, and the named category subtotals listed in rule 2.

### Validity rules

1. If no qualifying total (per Normalization rules 1–2) exists on the document → skip the rule.
2. If no valid deduction items remain in that section → skip the rule. Never attempt or report a self-computed total in this case.
3. Calculate: sum of all included current deduction items. Compare to the qualifying total.
   - If match → `valid: true`.
   - If mismatch → `valid: false`.

---

## 7. Rule: YTD_Total_Deductions

Same logic as `Current_Total_Deductions` (§6), applied to the YTD column — never the current-period value. Read the qualifying YTD total from the document's own printed YTD deductions subtotal line (or an unlabeled YTD subtotal row immediately after the final item in a Deductions or Withholdings section). If none exists → skip the rule.

---

## 8. Rule: Current_Net_Pay

Net pay is **not** simply Gross − one "Total Deductions" figure. Many layouts print several separate deduction (or addition) category totals between the gross line and the net line, and each one must be subtracted (or added) as its own term.

### Normalization rules

1. Net pay formula: `Current Gross Pay − all separately printed deduction category totals between gross and net` (never `Current Gross Pay − Current Total Deductions` alone).
2. Read the current-period gross total from the earnings section's own printed total row.
3. Enumerate the deduction terms: walk from that gross total down to the Net Pay line and list every section that prints its own total row — for example Taxes, Statutory, Employee Taxes, Pre-Tax, After-Tax, Benefits, Deductions, Withholdings, Retenues, or Adjustments to Net Pay. Each printed section total contributes exactly one term.
   - When a summary row's column headers name those same sections (e.g. EARNINGS | TAXES | AFTER-TAX | NET PAY), that row is the authoritative list: subtract one term per deduction column it names.
   - Include each section total exactly once; never mix a section total with that same section's individual line items.
   - Never assume one printed total already contains another — when two totals are printed separately, subtract both, even when one of them is labelled Total Deductions.
   - A printed amount that increases net pay is added with `+` rather than subtracted.
   - Exclude employer-paid amounts, taxable-benefit-only rows (TB / TXB), informational balances, memo rows, and every YTD value.
4. Exclude any operand with a non-numerical value.

### Validity rules

1. Read the **stated** Current Net Pay from the document's own dedicated printed Net Pay line. If no dedicated Net Pay line exists → skip the rule.
2. If the gross total needed in Normalization rule 2 is missing or non-numerical → skip the rule; do not report a false mismatch.
3. Calculate the gross total adjusted by each enumerated term, in the order the terms are printed, and compare with stated value.
   - If match → `valid: true`.
   - If mismatch → `valid: false`. On a mismatch, re-walk the gross-to-net region once: confirm that the number of terms in the formula equals the number of printed deduction section totals between gross and net before concluding a true mismatch. Never invent a term, and never take the difference between the computed result and stated as an operand.

---

## 9. Rule: YTD_Net_Pay

Same logic as `Current_Net_Pay` (§8), applied to the YTD column — enumerate every YTD section total printed between the YTD gross line and the YTD Net Pay line, and exclude every current-period value. Read the **stated** YTD Net Pay from the document's own dedicated printed YTD Net Pay line. If no dedicated YTD Net Pay line exists → skip the rule.

---

## 10. Rule: Expected_Fields

Read the following fields:
- Employer_Name
- Current_Regular_Pay
- YTD_Regular_Pay
- Pay_Date
- YTD_CPP_QPP
- Current_CPP_QPP
- YTD_EI
- Current_EI

### Normalization rules

1. **Employer_Name** — Record only the organization name. If a name-plus-address string is returned, split at the first street-number token and retain only the text before it.
   - `"Acme Corp, 123 Main St, Toronto"` → `"Acme Corp"`

2. **Current_Regular_Pay** — Current-period amount for standard regular pay or salary (not the rate amount). Look for: Regular, Regular Pay, Regular Earnings, Regular Time. If none found, use first available: Salary, Hourly Wage, Gross Salary (French: Salaire Brut), Commission, Overtime, Shift Premium, Bank Stat, Maternity Top-Up, Bonus, or similar.

3. **YTD_Regular_Pay** — YTD amount for the same label as `Current_Regular_Pay`.

4. **Pay_Date** — May appear as Advice Date, Pay Date, Payment Date, Cheque Date, or Deposit Date. Format as YYYYMMDD.

5. **CPP/QPP fields** — May appear as Government Pension. Use `YTD_CPP_QPP` / `Current_CPP_QPP` as the key regardless of whether the document labels it as CPP-only or QPP-only. These fields capture the **base** CPP/QPP contribution only — exclude any amount from a separate CPP2/QPP2 second-contribution row.

### Validity rules

1. A field is `present: true` when its extracted value is non-blank, and `present: false` with `value: ""` when its value is blank or absent.
2. A field is `valid: true` when present and non-blank; `valid: false` when missing or blank.

---

## 11. Rule: Numerical_Fields

Check all numerical cells in the document for non-numeric content.

### Validity rules

1. A cell is **valid** if it is: empty, or contains only numbers, symbols, or punctuation (e.g. `$`, `,`, `.`, `-`).
2. A cell is **invalid** if it contains text where a number is expected (e.g. `"amount"`, `"three hundred"`).
3. Consider whether special characters or symbols make sense for financial or business reasons before marking a cell invalid.
4. If **all** cells are valid → `valid: true`.
5. If **any** cell is invalid → `valid: false`, and record each invalid cell.

---

## 12. Rule: EI

Read Pay_Date, Current_EI, and YTD_EI from the document. Look up the annual EI cap from `ei_data` for the pay year derived from Pay_Date.

Execution is split by value pattern: first classify `Current_EI`/`YTD_EI` into exactly one of three patterns, then apply only that pattern's validity rule. The annual cap is looked up the same way regardless of which pattern applies — it is retained for audit (`EI.Cap`) even when a pattern's validity does not depend on it.

### Normalization rules

1. Format Pay_Date as YYYYMMDD.
2. Record `Current` and `YTD` as the verbatim string from the document.
3. When a value is present but zero, use `"0"` (not `"0.00"`).
4. When a value is absent from the document, use `""`.

### Value patterns and validity rules

| Pattern | Condition | Result |
|-----------|-----------|--------|
| Current-period deduction present | Current EI is non-zero | `valid: true` (annual cap is not checked). |
| No EI ever recorded | Current EI is 0 or blank **and** YTD EI is also 0 or blank | `valid: false`. |
| Year-to-date compared against cap | Current EI is 0 or blank **and** YTD EI is not 0 or blank | If the annual cap cannot be determined → `valid: false`. Otherwise, if `YTD EI ≤ EI cap` → `valid: true`; else → `valid: false`. |

---

## 13. Rule: CPP

Read CPP/QPP values from the document, determine the employee's province and pay date, then compare against CRA annual caps.

### Normalization rules

1. Determine the employee's **Province** as a two-letter code from the employee address. If province cannot be determined → `valid: false` for all pension entries.
2. Format Pay_Date as YYYYMMDD.
3. Extract YTD_Gross_Pay (needed for CPP2/QPP2 pensionable cap check).
4. If `Province == "QC"` → use QPP and QPP2 caps from `qpp_data` and `qpp2_data`. Otherwise → use CPP and CPP2 caps from `cpp_data` and `cpp2_data`.
5. When a value is present but zero, use `"0"` (not `"0.00"`). When a value is absent from the document, use `""`.

### 13.1 Determine pension presentation branch

First, check whether the document has **no** CPP/QPP/CPP2/QPP2/Government Pension deduction row at all. If so, skip the branch table below entirely — see the "No pension row" result under Validity rules.

Otherwise, whether a separate CPP2/QPP2 row exists (Branch B vs. C/D/E) is determined from the
pre-extracted `CPP2_QPP2_Label` field (non-blank → a separate row exists somewhere in
the document, searched across every table/section, not only the one containing the
base CPP/QPP row), not by re-scanning the document directly.

| Branch | Condition | Output key |
|--------|-----------|------------|
| **A** Pre-2024 | `Pay_Date < 20240101` | `CPP` or `QPP` only |
| **B** Separate post-2024 | `Pay_Date ≥ 20240101` and `CPP2_QPP2_Label` is non-blank | `CPP`+`CPP2` or `QPP`+`QPP2` |
| **C** Combined Government Pension | `Pay_Date ≥ 20240101`, `CPP2_QPP2_Label` is blank, and a single row's own label or text explicitly states it covers both components (e.g. literally titled "Government Pension") | `Combined_CPP` / `Combined_QPP` |
| **D** Combined under CPP/QPP (over cap) | `Pay_Date ≥ 20240101` and `CPP2_QPP2_Label` is blank and `YTD_Gross_Pay > pensionable cap` | `Combined_CPP` / `Combined_QPP` |
| **E** CPP only, under pensionable cap | `Pay_Date ≥ 20240101` and `CPP2_QPP2_Label` is blank and `YTD_Gross_Pay ≤ pensionable cap` | `CPP` or `QPP` only, plus a `CPP2`/`QPP2` not-required sub-entry |

Check the branches in this order: **C/D first** (when `CPP2_QPP2_Label` is blank, determine whether `YTD_Gross_Pay` exceeds the pensionable cap — branch D if it does, branch E if it does not), **then B** (a separate CPP2/QPP2 row exists, regardless of its amounts), falling back to the explicit-label case in **C** only when a single row's own text states it combines both components.

> A single printed pension row, by itself, is **not** evidence of "combined" — both Branch D (`post_2024_combined`, via the pensionable-cap check) and Branch E normally show only one row on the document. Do not conclude "combined" merely because only one row is visible; only apply Branch C directly when the row's own label explicitly says it combines both components, and when in doubt check the pensionable-cap condition (Branch D/E) first.
>
> A generic pension-plan row (e.g. "Defined Cont. Pension", "Registered Pension Plan") that does **not** contain a CPP/QPP keyword is not a CPP/QPP row at all — never let it substitute for the real CPP/QPP or CPP2/QPP2 row.

### Validity rules

**No pension row:** The document has no CPP/QPP/CPP2/QPP2/Government Pension deduction row at all. This is a finding, not a skip: emit a single entry under `CPP` (or `QPP` for Quebec) with `Current: ""`, `YTD: ""`, `Cap` as determined from the reference table, `valid: false`.

**Branch A — Pre-2024 (CPP or QPP only):**

| Condition | Result |
|-----------|--------|
| Current CPP/QPP non-zero | Skip. `valid: true`. |
| Current and YTD both 0 or blank | `valid: false`. |
| Current 0/blank, YTD not 0/blank | If `YTD ≤ cap` → `valid: true`; else `valid: false`. |

**Branch B — Separate CPP + CPP2 (or QPP + QPP2), post-2024:**

Apply the same 3-row logic from Branch A independently to each of CPP/QPP and CPP2/QPP2.

For CPP2/QPP2 specifically: when both current and YTD are 0 or blank, check `YTD_Gross_Pay`:
- If `YTD_Gross_Pay ≤ pensionable cap` → `valid: true` with `"note": "CPP2/QPP2 not required"`.
- Otherwise → `valid: false`.

**Branch C & D — Combined under `Combined_CPP` / `Combined_QPP`:**

Cap = `CPP/QPP cap + CPP2/QPP2 cap` for the pay year derived from `Pay_Date`.

| Condition | Result |
|-----------|--------|
| Current non-zero | Skip. `valid: true`. |
| Current and YTD both 0 or blank | `valid: false`. |
| Current 0/blank, YTD not 0/blank | If `YTD ≤ combined cap` → `valid: true`; else `valid: false`. |

**Branch E — Post-2024, CPP only, under pensionable cap:**

Apply the same 3-row logic as Branch A to the CPP/QPP row only, then **also** emit a `CPP2`/`QPP2` sub-entry: `Current: "0"`, `YTD: "0"`, `Cap` = the CPP2/QPP2 cap for the pay year (or `""` if unavailable), `valid: true`, with `"note": "CPP2/QPP2 not required"`.

> For Quebec employees, replace `CPP`/`CPP2` keys with `QPP`/`QPP2` throughout, **including** the combined-branch key: use `Combined_QPP` (not `Combined_CPP`) for Quebec.
