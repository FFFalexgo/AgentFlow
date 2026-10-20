# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: <execution_id>
- Graph ID: paystub_standard

## Predefined variables

### `page_map`

Definition: Mapping of page keys to their image and OCR file paths within the request documents.

Scope: The paystub under review

Scope kind: Document

Value:

### `html_table`

Definition: The paystub image content converted to HTML table format, enabling agents to clearly read and parse the structured tabular data.

Scope: The paystub under review

Scope kind: Document

Value:

### `document_fields`

Definition: Paystub fields extracted by the pre-run hook. JSON object with keys: Employer_Name, Employee_Address, Province, Current_Regular_Pay, YTD_Regular_Pay, Pay_Date, Start_Date, End_Date, YTD_CPP_QPP, Current_CPP_QPP, CPP2_QPP2_Label, Current_CPP2_QPP2, YTD_CPP2_QPP2, YTD_EI, Current_EI, Current_Net_Pay, YTD_Net_Pay, Current_Total_Deductions, YTD_Total_Deductions. Province is a two-letter code or "" when unresolved; "" means not found.

Scope: The paystub under review

Scope kind: Document

Value:

## Agent working memory
