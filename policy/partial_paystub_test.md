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

# Paystub Checks (Implemented)

---

## Summary

This policy defines the fraud-check requirements for paystub validation that are currently implemented by the skill. It covers the checks the tool actually performs:

1. **Field Extraction & Identification** — The tool confirms presence of expected fields (employer name, regular pay, YTD values, payment date, CPP/QPP, EI) and verifies that numerical fields contain valid content.
2. **Government Deduction Cap Checks** — The tool validates the annual EI cap.

The rules below are ordered to match the skill's rule inventory.

---

## 1. Pay Calculations & Validation

### 1.1 Current base pay check

**Information:** The current base pay should equal rate × hours.

- **Description:** Recalculate current base pay from rate and hours.

- **Requirements:**
  - Calculate the current base pay as rate × hours.
  - If the hours or rate values are missing, empty, non-numerical, or zero, leave the formula blank.
  - If the rate already equals the current base pay, ignore hours and use the rate as the base pay.

- **If this fails:** Invalid

### 1.2 Current gross pay check

**Information:** The current gross pay should equal the sum of all current earnings items.

- **Description:** Recalculate current gross pay from all current earnings items.

- **Requirements:**
  - Calculate the current gross pay as the sum of all Current items that represent earnings.
  - Excluding items that are not earnings (such as advanced repayment, pension plan contributions, union dues, and taxable benefits (TBI)).
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Invalid

---

## 2. Field Extraction & Identification

### 2.1 Expected field presence check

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

- **If this fails:** Invalid

### 2.2 Numerical field content check

**Information:** All numerical fields have numerical values, not text.

- **Description:** Verify that each cell contains the characters it is supposed to contain.

- **Requirements:**
  - Check that every cell contains the type of characters it is supposed to.
  - Cells that are empty, or that contain only numbers, symbols, or punctuation, are valid.

- **If this fails:** Invalid

---

## 3. Government Deduction Cap Checks

### 3.1 EI annual limit check

**Information:** YTD EI deductions should be within the annual limit if current EI deductions are 0.

- **Description:** Validate the YTD EI deductions against the CRA EI annual cap when current EI is 0.

- **Requirements:**
  - Compare the EI values against the CRA EI annual limit data, and include the pay date in the result.
  - When Current EI is non-zero, skip the check and treat it as valid.
  - When both Current and YTD EI are 0 or blank, skip this check and treat it as invalid.
  - When Current EI is 0 or blank and YTD EI is not 0 or blank, treat this as valid if YTD EI ≤ the EI cap; otherwise treat it as invalid.

- **If this fails:** Invalid
