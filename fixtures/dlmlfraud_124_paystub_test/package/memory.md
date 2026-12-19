# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: <execution_id>
- Graph ID: dlmlfraud_124_paystub

## Predefined variables

### `payment_date`

Definition: Paystub payment date (also shown as Advice Date), used to select the applicable CRA annual caps and reported in the cap checks. Value: one string in YYYY-MM-DD form, for example 2026-08-14, or null when the document shows no readable date. Never an object or a map keyed by document.

Scope: The paystub under review

Scope kind: Document

Type: str

Value:

### `paystub_header`

Definition: Identifying fields from the paystub header: employer name, employer address exactly as printed including any province or territory code, employee name and identifier, pay period begin and end, check date, advice date, and check number. The annual-cap checks select the applicable CRA data set from the address, so it is recorded verbatim rather than interpreted.

Scope: The paystub under review

Scope kind: Document

Type: dict

Value:

### `earnings_lines`

Definition: Every earnings line on the paystub, each with its description as printed, hours, rate, current amount, year-to-date hours, and year-to-date amount. A field the document leaves blank is recorded as absent rather than zero, because a blank amount and a zero amount lead to different findings.

Scope: The paystub under review

Scope kind: Document

Type: list

Value:

### `deduction_lines`

Definition: Every deduction line on the paystub, grouped by the section it appears under such as pre-tax deductions, employee taxes, and post-tax deductions, each with its description as printed and its current and year-to-date amounts. A field the document leaves blank is recorded as absent rather than zero.

Scope: The paystub under review

Scope kind: Document

Type: dict

Value:

### `summary_totals`

Definition: The reported paystub summary totals, each with its current and year-to-date amount: gross pay, each deduction category total, and net pay. Recorded separately from the line items they summarize, because the recalculation checks compare a computed sum against them.

Scope: The paystub under review

Scope kind: Document

Type: dict

Value:

## Agent working memory
