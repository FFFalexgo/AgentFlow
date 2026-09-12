# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: <execution_id>
- Graph ID: partial_paystub_check

## Predefined variables

### `employer_name`

Definition: The employer or company name as it appears on the paystub, including a name found in the logo.

Scope: document

Value:



### `current_regular_pay`

Definition: The Current Regular Pay or Salary Amount (may appear as "Regular Time"); this is the current period amount, not the rate.

Scope: document

Value:



### `ytd_regular_pay`

Definition: The YTD Regular Pay or Salary Amount (may appear as "Regular Time").

Scope: document

Value:



### `payment_date`

Definition: The Payment Date (may appear as "Advice Date"), recorded in ISO format YYYY-MM-DD.

Scope: document

Value:



### `ytd_cpp_qpp`

Definition: The YTD CPP/QPP deduction value (may appear as Government Pension).

Scope: document

Value:



### `current_cpp_qpp`

Definition: The Current CPP/QPP deduction value (may appear as Government Pension).

Scope: document

Value:



### `current_ei`

Definition: The Current EI deduction value captured from the paystub during expected-field extraction; blank when the field is absent.

Scope: document

Value:



### `year_to_date_ei`

Definition: The YTD EI deduction value captured from the paystub during expected-field extraction; blank when the field is absent.

Scope: document

Value:



## Agent working memory
