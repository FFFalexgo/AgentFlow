---
# ============================================================
# POLICY HEADER
# ============================================================
policy_id: DLMLFRAUD-124-PAYSTUB
policy_type: "Paystub Check"
version: 0.1.0
status: draft                         # draft | review | approved
owner: ""
last_updated: 2026-07-09
---

# Paystub Checks

---

## Summary

This policy defines the fraud-check requirements for paystub validation. It covers six areas of validation:

1. **Presentation & Localization** — Template comparison results must be displayed side-by-side, and rule labels must be shown in French for French-language paystubs.
2. **Document Routing & Exceptions** — Government-issued paystubs (Service Canada, National Defence, Government of Canada) receive suppressed or limited validation; blank pages are skipped; and CPP2 validation has been removed entirely.
3. **Field Extraction & Identification** — The tool must confirm presence of expected fields (employer name, regular pay, YTD values, payment date, CPP/QPP, EI), verify that numerical fields contain valid content, detect payment-date aliases, and recognize a broad set of valid pay types in both English and French.
4. **Pay Calculations & Validation** — The tool recalculates and cross-checks base pay, gross pay, total deductions, and net pay for both current and YTD figures. It also handles negative/parenthetical deductions, sick adjustments, multi-page aggregation, and annual EI and CPP/QPP/CPP2 cap validation.
5. **Date / Business-Day Checks** — Deposit dates must fall on valid business days, excluding weekends and statutory holidays.
6. **Anomaly Detection** — Static net pay amounts ending in `.00` across pay periods are flagged as suspicious.

Final disposition follows a three-tier decision: **Reject** if any Reject-level check fails, **Suspicious** if any Suspicious-level check fails, and **Clear** otherwise.

---

## 1. Presentation & Localization

### 1.1 Side-by-side template results

**Information:** Template comparison results should be displayed side-by-side so that documents can be compared more easily without sweeping views.

- **Description:** Display template comparison results side-by-side for easier comparison.

- **Requirements:**
  - Template comparison results should be presented in a side-by-side layout that places the submitted document and the matched template next to each other.
  - The side-by-side view should let a reviewer compare corresponding fields directly, without sweeping across or toggling between separate views.

- **If this fails:** Reject

### 1.2 French localization of rules

**Information:** For French paystubs, the rule or line item being checked should be displayed in French so that rule failures are clearly and correctly localized.

- **Description:** Display the rule or line item being checked in French for French paystubs.

- **Requirements:**
  - For French paystubs, the rule or line item being checked should be displayed in French rather than English.
  - The localized rule and line-item labels should match the terminology used on the document so that rule failures are clearly and correctly understood by French-language reviewers.

- **If this fails:** Reject

---

## 2. Document Routing & Exceptions

### 2.1 Government paystub rule suppression

**Information:** Suppress validation rules for Service Canada, National Defence paystubs, and Government of Canada paystubs, with limited checks applied based on document type.

- **Description:** Suppress validation rules for Service Canada, National Defence, and Government of Canada paystubs, applying only limited checks based on document type.

- **Requirements:**
  - The tool should identify Service Canada, National Defence, and Government of Canada paystubs.
  - For these employers, the standard validation rules should be suppressed.
  - Only a limited set of checks should be applied, selected based on the document type.

- **If this fails:** Reject

### 2.2 Skip blank pages

**Information:** Do not run validation checks on blank pages to prevent incorrect flags and ensure only relevant paystub data is evaluated.

- **Description:** Do not run validation checks on blank pages.

- **Requirements:**
  - The tool should detect blank pages within a paystub submission.
  - Validation checks should not be run on blank pages, so that only relevant paystub data is evaluated and incorrect flags are avoided.

- **If this fails:** Reject

### 2.3 Remove CPP2 validation

**Information:** Remove the CPP2 validation rule entirely, as CPP2 can be blank when the contributor has not reached the applicable threshold.

- **Description:** Remove the CPP2 validation rule entirely.

- **Requirements:**
  - The CPP2 validation rule should be removed entirely, so CPP2 amounts are no longer validated or flagged.
  - CPP2 can legitimately be blank when the contributor has not reached the applicable earnings threshold.

- **If this fails:** Reject

---

## 3. Field Extraction & Identification

### 3.1 Expected field presence check

**Information:** The expected fields must be present in the document.

- **Description:** Confirm that the expected paystub fields are present and capture their values.

- **Requirements:**
  - The tool should check whether each expected paystub field is present; if a field is present, capture its content/value, and if it is absent, record an empty value.
  - Fields may appear in English or French.
  - The expected fields are:
    - Employer (Company) Name — can be found in the logo.
    - Current Regular Pay/Salary Amount — the "current" amount for standard, regular pay or salary; may appear as "Regular Time", not the "rate" amount.
    - YTD Regular Pay/Salary Amount — the "YTD" amount for standard, regular pay or salary; may appear as "Regular Time".
    - Payment Date — may appear as "Advice Date".
    - YTD CPP/QPP — may appear as Government Pension.
    - Current CPP/QPP — may appear as Government Pension.
    - YTD EI.
    - Current EI.

- **If this fails:** Reject

### 3.2 Numerical field content check

**Information:** All numerical fields have numerical values, not text.

- **Description:** Verify that each cell contains the characters it is supposed to contain.

- **Requirements:**
  - The tool should check that every cell contains the type of characters it is supposed to, using contextual reasoning rather than rigid rules.
  - Before marking a cell as invalid, consider whether the field could legitimately contain special characters for financial or business reasons.
  - Cells that are empty, or that contain only numbers, symbols, or punctuation, are valid.
  - If any cell is invalid, return the field name and its content; if all fields are valid, return an empty result.

- **If this fails:** Reject

### 3.3 Payment date alias detection

**Information:** Support payment date alias detection to ensure the payment date is identified even when labeled differently on the document.

- **Description:** Identify the payment date even when it is labeled differently on the document.

- **Requirements:**
  - The tool should detect payment date aliases so the payment date is identified even when it is labeled with a different heading on the document (for example, wording other than "Payment Date").
  - Once identified through an alias, the payment date should be used by the downstream date-based checks.

- **If this fails:** Reject

### 3.4 Identify valid pay types

**Information:** Support identification of all pay types on paystubs, ensuring documents are not flagged as suspicious when "Regular Pay" is not present but other valid pay types are detected.

- **Description:** Recognize valid pay types on the paystub so the document is not flagged as suspicious when "Regular Pay" is not present but another valid pay type is detected.

- **Requirements:**
  - The tool should recognize multiple pay types, including Bank Stat, Commission, Shift Premium, Overtime, Hourly Wage, Salary, Maternity Top-Up, Bonus, and Gross Salary (including French: "Salaire Brut") etc.
  - If "Regular Pay" is not found, the system should search for alternative pay type line items.
    - If any valid pay type is identified, the paystub should not be flagged as suspicious due to missing "Regular Pay".
  - The system should support both English and French pay type labels.
  - If no valid pay type is identified, existing validation behavior should apply.

- **If this fails:** Reject

---

## 4. Pay Calculations & Validation

### 4.1 Current base pay check

**Information:** The current base pay should equal rate × hours.

- **Description:** Recalculate current base pay from rate and hours.

- **Requirements:**
  - Calculate the current base pay as rate × hours.
  - If the hours or rate values are missing, empty, non-numerical, or zero, leave the formula blank.
  - If the rate already equals the current base pay, ignore hours and use the rate as the base pay.

- **If this fails:** Reject

### 4.2 Current gross pay check

**Information:** The current gross pay should equal the sum of all current earnings items.

- **Description:** Recalculate current gross pay from all current earnings items.

- **Requirements:**
  - Calculate the current gross pay as the sum of all Current items that represent earnings.
  - Use reasoning to determine which line items represent an increase in pay, carefully excluding items that are not earnings (such as advanced repayment, pension plan contributions, union dues, and taxable benefits (TBI)).
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Reject

### 4.3 YTD gross pay check

**Information:** The YTD gross pay should equal the sum of all YTD earnings items.

- **Description:** Recalculate YTD gross pay from all YTD earnings items.

- **Requirements:**
  - Calculate the YTD gross pay as the sum of all YTD items that represent earnings.
  - Use reasoning to determine which line items represent an increase in pay, carefully excluding items that are not earnings (such as advanced repayment, pension plan contributions, union dues, and taxable benefits (TBI)).
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Reject

### 4.4 Current total deductions check

**Information:** The current total deductions should equal the sum of all current deduction items.

- **Description:** Recalculate current total deductions from all current deduction items.

- **Requirements:**
  - Calculate the total deductions as the sum of all Current deduction items.
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Reject

### 4.5 YTD total deductions check

**Information:** The YTD total deductions should equal the sum of all YTD deduction items.

- **Description:** Recalculate YTD total deductions from all YTD deduction items.

- **Requirements:**
  - Calculate the total deductions as the sum of all YTD deduction items.
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Reject

### 4.6 Current net pay check

**Information:** The current net pay should equal current gross pay - current total deductions.

- **Description:** Recalculate current net pay from current gross pay and current total deductions.

- **Requirements:**
  - Calculate the current net pay by subtracting Current Total Deductions from Current Gross Pay.
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Reject

### 4.7 YTD net pay check

**Information:** The YTD net pay should equal YTD gross pay - YTD total deductions.

- **Description:** Recalculate YTD net pay from YTD gross pay and YTD total deductions.

- **Requirements:**
  - Calculate the YTD net pay by subtracting YTD Total Deductions from YTD Gross Pay.
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Reject

### 4.8 Negative / parenthetical deductions

**Information:** Handle negative and parenthetical deduction values correctly during calculations to ensure accurate totals for duplicate line items.

- **Description:** Correctly handle negative and parenthetical deduction values for duplicate line items during calculations.

- **Requirements:**
  - The tool should correctly interpret negative deduction values and deduction values shown in parentheses (which represent negatives).
  - These values should be applied correctly during calculations so that totals for duplicate line items are accurate.

- **If this fails:** Reject

### 4.9 Sick adjustment YTD handling

**Information:** Account for sick adjustments when validating YTD values, and only flag as suspicious if discrepancies remain after applying sick adjustment logic.

- **Description:** Apply sick adjustment logic when validating YTD values and only flag if discrepancies remain.

- **Requirements:**
  - When validating YTD values, the tool should account for sick adjustments that legitimately change the expected YTD totals.
  - The paystub should only be flagged as suspicious if a discrepancy remains after the sick adjustment logic has been applied.

- **If this fails:** Reject

### 4.10 Multi-page aggregation

**Information:** Support multi-page paystub calculations by aggregating Gross Pay, YTD, and other fields across all pages, and executing validation rules at a combined (paystub-level) view.

- **Description:** Aggregate Gross Pay, YTD, and other fields across all pages and run rules at a combined paystub-level view.

- **Requirements:**
  - The tool should aggregate Gross Pay, YTD, and other relevant fields across all pages of a multi-page paystub.
  - Validation rules should be executed against the combined, paystub-level totals rather than on individual pages in isolation.

- **If this fails:** Reject

### 4.11 EI annual limit check

**Information:** YTD EI deductions should be within the annual limit if current EI deductions are 0.

- **Description:** Validate the YTD EI deductions against the CRA EI annual cap when current EI is 0.

- **Requirements:**
  - Compare the EI values against the CRA EI annual limit data, and include the pay date in the result.
  - When Current EI is non-zero, skip the check and treat it as valid.
  - When both Current and YTD EI are 0 or blank, skip the check and treat it as invalid.
  - When Current EI is 0 or blank and YTD EI is not 0 or blank, treat it as valid if YTD EI ≤ the EI cap; otherwise treat it as invalid.

- **If this fails:** Reject

### 4.12 CPP/CPP2/QPP annual limit check

**Information:** YTD CPP/CPP2/QPP deductions should be within the annual limit if current CPP/CPP2/QPP deductions are 0.

- **Description:** Validate the YTD CPP/CPP2/QPP deductions against the applicable CRA annual caps, based on province and pay date.

- **Requirements:**
  - Compare the CPP/QPP and CPP2/QPP2 values against the CRA CPP, QPP, CPP2, and QPP2 annual data, and include the pay date in the result.
  - If the document is not a Canadian paystub, skip the check and treat it as invalid, setting Current and YTD to blank.
  - Determine the employee's province from the address on the paystub: use QPP/QPP2 data for Quebec, otherwise use CPP/CPP2 data.
  - For pay dates before 2024-01-01, only check CPP/QPP (do not check CPP2/QPP2 or Government Pension):
    - Valid when Current CPP/QPP is non-zero.
    - Invalid when both Current and YTD CPP/QPP are 0 or blank.
    - When Current is 0 or blank and YTD is not, valid if YTD CPP/QPP ≤ the CPP/QPP cap; otherwise invalid.
  - For pay dates on or after 2024-01-01, evaluate CPP/QPP and CPP2/QPP2, handling cases where they are listed separately, combined under "Government Pension", or combined under CPP/QPP:
    - CPP/QPP is valid when Current is non-zero, invalid when both Current and YTD are 0 or blank, and otherwise valid only when YTD ≤ the CPP/QPP cap.
    - CPP2/QPP2 is valid when Current is non-zero; when both Current and YTD are 0 or blank it is valid (marked "CPP2/QPP2 not required") if YTD Gross Pay ≤ the CPP/QPP pensionable cap, otherwise invalid; and when Current is 0 or blank with a YTD value it is valid only when YTD ≤ the CPP2/QPP2 cap.
    - When the amounts are combined under Government Pension or under CPP/QPP, use a cap equal to the CPP/QPP cap plus the CPP2/QPP2 cap and validate the YTD value against that combined cap.

- **If this fails:** Reject

---

## 5. Date / Business-Day Checks

### 5.1 Deposit date business-day check

**Information:** Validate paystub deposit dates to ensure they fall on business days (excluding statutory holidays).

- **Description:** Ensure paystub deposit dates fall on business days, excluding statutory holidays.

- **Requirements:**
  - The tool should validate the paystub deposit date to confirm it falls on a business day.
  - Weekends and statutory holidays should not be treated as valid business days.

- **If this fails:** Reject

---

## 6. Anomaly Detection

### 6.1 Static net pay detection

**Information:** Detect static net pay amounts with .00 decimal values and flag them as suspicious.

- **Description:** Detect static net pay amounts with .00 decimal values and flag them as suspicious.

- **Requirements:**
  - The tool should detect static net pay amounts that end in .00 decimal values across pay periods.
  - Such static, round net pay amounts should be flagged as suspicious.

- **If this fails:** Reject

---

## Decision Logic

Decide the final result like this:

1. If **any enabled check that says "Reject" fails** → final result is **Reject**.
2. Otherwise, if **any enabled check that says "Suspicious" fails** → final result is **Suspicious**.
3. Otherwise → final result is **Clear**.


---

## Change Log

| Version | Date       | Author | Change          |
|---------|------------|--------|-----------------|
| 0.1.0   | 2026-07-09 |        | Initial policy. |

