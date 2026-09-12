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

1. **Pay Calculations & Validation** — The tool recalculates and cross-checks base pay, gross pay, total deductions, and net pay for both current and YTD figures, and validates annual EI and CPP/QPP/CPP2 caps.
2. **Field Extraction & Identification** — The tool confirms presence of expected fields (employer name, regular pay, YTD values, payment date, CPP/QPP, EI) and verifies that numerical fields contain valid content.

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

### 1.3 YTD gross pay check

**Information:** The YTD gross pay should equal the sum of all YTD earnings items.

- **Description:** Recalculate YTD gross pay from all YTD earnings items.

- **Requirements:**
  - Calculate the YTD gross pay as the sum of all YTD items that represent earnings.
  - Excluding items that are not earnings (such as advanced repayment, pension plan contributions, union dues, and taxable benefits (TBI)).
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Invalid

### 1.4 Current total deductions check

**Information:** The current total deductions should equal the sum of all current deduction items.

- **Description:** Recalculate current total deductions from all current deduction items.

- **Requirements:**
  - Calculate the total deductions as the sum of all Current deduction items.
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Invalid

### 1.5 YTD total deductions check

**Information:** The YTD total deductions should equal the sum of all YTD deduction items.

- **Description:** Recalculate YTD total deductions from all YTD deduction items.

- **Requirements:**
  - Calculate the total deductions as the sum of all YTD deduction items.
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Invalid

### 1.6 Current net pay check

**Information:** The current net pay should equal current gross pay - current total deductions.

- **Description:** Recalculate current net pay from current gross pay and current total deductions.

- **Requirements:**
  - Calculate the current net pay by subtracting Current Total Deductions from Current Gross Pay.
  - Exclude any item that uses non-numerical values from the calculation.

- **If this fails:** Invalid

### 1.7 YTD net pay check

**Information:** The YTD net pay should equal YTD gross pay - YTD total deductions.

- **Description:** Recalculate YTD net pay from YTD gross pay and YTD total deductions.

- **Requirements:**
  - Calculate the YTD net pay by subtracting YTD Total Deductions from YTD Gross Pay.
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

### 3.2 CPP/CPP2/QPP annual limit check

**Information:** YTD CPP/CPP2/QPP deductions should be within the annual limit if current CPP/CPP2/QPP deductions are 0.

- **Description:** Validate the YTD CPP/CPP2/QPP deductions against the applicable CRA annual caps, based on province and pay date.

- **Requirements:**
  - Compare the CPP/QPP and CPP2/QPP2 values in given paystub against the CRA annual caps (CPP, QPP, CPP2, and QPP2 data), and include the pay date in the result.
  - If the document is not a Canadian paystub, skip the check and treat it as invalid, setting Current and YTD to blank.
  - Determine the employee's province from the address on the paystub: use QPP/QPP2 data for Quebec, otherwise use CPP/CPP2 data.
  - For pay dates before 2024-01-01, only check CPP/QPP (do not check CPP2/QPP2 or Government Pension):
    - Valid when Current CPP/QPP is non-zero.
    - Invalid when both Current and YTD CPP/QPP are 0 or blank.
    - When Current is 0 or blank and YTD is not, valid if YTD CPP/QPP ≤ the CPP/QPP cap; otherwise invalid.
  - For pay dates on or after 2024-01-01, evaluate CPP/QPP and CPP2/QPP2, handling cases where they are listed separately, combined under "Government Pension", or combined under CPP/QPP:
    - CPP/QPP is valid when Current is non-zero, invalid when both Current and YTD are 0 or blank, and otherwise valid only when YTD ≤ the CPP/QPP cap.
    - CPP2/QPP2 is valid when Current is non-zero; when both Current and YTD are 0 or blank it is valid if YTD Gross Pay ≤ the CPP/QPP pensionable cap, otherwise invalid; and when Current is 0 or blank with a YTD value it is valid only when YTD ≤ the CPP2/QPP2 cap.
    - When the amounts are combined under Government Pension or under CPP/QPP, use a cap equal to the CPP/QPP cap plus the CPP2/QPP2 cap and validate the YTD value against that combined cap.

- **If this fails:** Reject


---

## Change Log

| Version | Date       | Author | Change          |
|---------|------------|--------|-----------------|
| 0.1.0   | 2026-07-09 |        | Initial policy. |
