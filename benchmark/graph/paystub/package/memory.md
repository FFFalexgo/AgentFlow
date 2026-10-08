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

Definition: Fields extracted from the paystub document by the pre-run hook. JSON object with keys: Employer_Name, Employee_Address, Province, Current_Regular_Pay, YTD_Regular_Pay, Pay_Date, Start_Date, End_Date, YTD_CPP_QPP, Current_CPP_QPP, YTD_EI, Current_EI, Current_Total_Deductions, YTD_Total_Deductions. Province is a two-letter Canadian province code or "" when unresolved. A field set to "" means it was not found in the source.

Scope: The paystub under review

Scope kind: Document

Value:



## Agent working memory
