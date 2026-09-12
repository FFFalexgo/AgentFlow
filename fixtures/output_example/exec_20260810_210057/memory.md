/memory.md

# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: exec_20260810_210057
- Graph ID: partial_paystub_check

## Predefined variables

### `employer_name`

Definition: The employer or company name as it appears on the paystub, including a name found in the logo.

Scope: document

Value: Wal-Mart Canada Corp

### `current_regular_pay`

Definition: The Current Regular Pay or Salary Amount (may appear as "Regular Time"); this is the current period amount, not the rate.

Scope: document

Value: $1,159.06

### `ytd_regular_pay`

Definition: The YTD Regular Pay or Salary Amount (may appear as "Regular Time").

Scope: document

Value: $24,651.12

### `payment_date`

Definition: The Payment Date (may appear as "Advice Date"), recorded in ISO format YYYY-MM-DD.

Scope: document

Value: 2025-12-19

### `ytd_cpp_qpp`

Definition: The YTD CPP/QPP deduction value (may appear as Government Pension).

Scope: document

Value: $1,517.37

### `current_cpp_qpp`

Definition: The Current CPP/QPP deduction value (may appear as Government Pension).

Scope: document

Value: $64.69

### `current_ei`

Definition: The Current EI deduction value captured from the paystub during expected-field extraction; blank when the field is absent.

Scope: document

Value: $20.04

### `year_to_date_ei`

Definition: The YTD EI deduction value captured from the paystub during expected-field extraction; blank when the field is absent.

Scope: document

Value: $475.64

## Agent working memory

- Source document for this execution: files/page_2218871_masked.jpg, a Wal-Mart Canada Corp "Statement of Earnings and Deductions" biweekly paystub (pay period 11/29/2025-12/12/2025, pay date 12/19/2025). Job title (CAN) MEAT ASSOCIATE. Used "REGULAR EARNINGS" row for regular pay, "CPP EMPLOYEE CONTRIBUTION" row for CPP/QPP, and "EI EMPLOYEE PREMIUMS" row for EI values. All eight predefined fields were read with high confidence directly from the image; none were left blank.