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
| 6 | `Current_Net_Pay` | calc | The current net pay should equal current gross pay - current total deductions. |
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

1. Identify the **hourly rate** and **hours worked** from the current-period earnings row.
2. If rate equals the current base pay value, ignore hours and use the rate value alone as the formula.

### Validity rules

1. If hours or rate are missing, empty, non-numerical, or zero → skip the rule.
2. If rate is not unambiguously hourly (e.g. labelled Weekly, Bi-weekly, Semi-monthly, Monthly, Annual) → skip the rule.
3. Read the **stated** Current Base Pay (or Regular Pay) total from the document's own printed summary line. If absent → skip the rule.
4. Calculate: `rate * hours`. Compare to stated value.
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

### Validity rules

1. Read the **stated** Current Gross Pay from the document's own printed summary line. If absent → skip the rule.
2. If no valid earnings items remain → skip the rule.
3. Calculate: sum of all included current earnings items. Compare to stated value.
   - If match → `valid: true`.
   - If mismatch → `valid: false`.

---

## 5. Rule: YTD_Gross_Pay

Same logic as `Current_Gross_Pay` (§4), applied to the YTD column. Read the **stated** YTD Gross Pay from the document's own printed YTD summary line. If absent → skip the rule.

---

## 6. Rule: Current_Total_Deductions

### Normalization rules

1. Include all current-period items in the **deductions** section of the paystub.
2. Exclude non-numerical items.

### Validity rules

1. Read the **stated** Current Total Deductions from the document's own printed deductions subtotal line (e.g. "Total Deductions", "Payroll Deductions"). If absent → skip the rule.
2. If no valid deduction items remain → skip the rule.
3. Calculate: sum of all included current deduction items. Compare to stated value.
   - If match → `valid: true`.
   - If mismatch → `valid: false`.

---

## 7. Rule: YTD_Total_Deductions

Same logic as `Current_Total_Deductions` (§6), applied to the YTD column. Read the **stated** YTD Total Deductions from the document's own printed YTD deductions subtotal line. If absent → skip the rule.

---

## 8. Rule: Current_Net_Pay

### Normalization rules

1. Net pay formula: `Current Gross Pay − Current Total Deductions`.
2. Use the values from the document's own printed summary lines or independently calculated values.
3. Exclude any operand with a non-numerical value.

### Validity rules

1. Read the **stated** Current Net Pay from the document's own dedicated printed Net Pay line. If no dedicated Net Pay line exists → skip the rule.
2. Calculate: `Current Gross Pay − Current Total Deductions`. Compare to stated value.
   - If match → `valid: true`.
   - If mismatch → `valid: false`.

---

## 9. Rule: YTD_Net_Pay

Same logic as `Current_Net_Pay` (§8), applied to the YTD column. Read the **stated** YTD Net Pay from the document's own dedicated printed YTD Net Pay line. If no dedicated YTD Net Pay line exists → skip the rule.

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

5. **CPP/QPP fields** — May appear as Government Pension. Use `YTD_CPP_QPP` / `Current_CPP_QPP` as the key regardless of whether the document labels it as CPP-only or QPP-only.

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

Whether a separate CPP2/QPP2 row exists (Branch B vs. C/D/E) is determined from the
pre-extracted `CPP2_QPP2_Label` field (non-blank → a separate row exists somewhere in
the document, searched across every table/section, not only the one containing the
base CPP/QPP row), not by re-scanning the document directly.

| Branch | Condition | Output key |
|--------|-----------|------------|
| **A** Pre-2024 | `Pay_Date < 20240101` | `CPP` or `QPP` only |
| **B** Separate post-2024 | `Pay_Date ≥ 20240101` and `CPP2_QPP2_Label` is non-blank | `CPP`+`CPP2` or `QPP`+`QPP2` |
| **C** Combined Government Pension | `Pay_Date ≥ 20240101` and both are combined under "Government Pension" or similar | `Combined_CPP` |
| **D** Combined under CPP/QPP (over cap) | `Pay_Date ≥ 20240101` and `CPP2_QPP2_Label` is blank and `YTD_Gross_Pay > pensionable cap` | `Combined_CPP` |
| **E** CPP only, under pensionable cap | `Pay_Date ≥ 20240101` and `CPP2_QPP2_Label` is blank and `YTD_Gross_Pay ≤ pensionable cap` | `CPP` or `QPP` only — CPP2/QPP2 not yet required |

### Validity rules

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

**Branch C & D — Combined under `Combined_CPP`:**

Cap = `CPP/QPP cap + CPP2/QPP2 cap` for the pay year derived from `Pay_Date`.

| Condition | Result |
|-----------|--------|
| Current non-zero | Skip. `valid: true`. |
| Current and YTD both 0 or blank | `valid: false`. |
| Current 0/blank, YTD not 0/blank | If `YTD ≤ combined cap` → `valid: true`; else `valid: false`. |

**Branch E — Post-2024, CPP only, under pensionable cap:**

Apply the same 3-row logic as Branch A to the CPP/QPP row only. Do not add a `CPP2`/`QPP2` sub-entry.

> For Quebec employees, replace `CPP`/`CPP2` keys with `QPP`/`QPP2` throughout. `Combined_CPP` key name is unchanged regardless of province.
