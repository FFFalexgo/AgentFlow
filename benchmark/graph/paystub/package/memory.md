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

Type: dict

Value:

### `html_table`

Definition: The paystub image content converted to HTML table format, enabling agents to clearly read and parse the structured tabular data.

Scope: The paystub under review

Scope kind: Document

Type: str

Value:

### `document_fields`

Definition: Paystub fields extracted by the pre-run hook. JSON object with keys: Employer_Name, Employee_Address, Province, Current_Regular_Pay, YTD_Regular_Pay, Pay_Date, Start_Date, End_Date, YTD_CPP_QPP, Current_CPP_QPP, CPP2_QPP2_Label, Current_CPP2_QPP2, YTD_CPP2_QPP2, YTD_EI, Current_EI, Current_Net_Pay, YTD_Net_Pay, Current_Total_Deductions, YTD_Total_Deductions. Province is a two-letter code or "" when unresolved; "" means not found.

Scope: The paystub under review

Scope kind: Document

Type: dict

Value:

### `ei_cap_reference`

Definition: CRA EI annual cap reference for the payment year, preloaded before the EI check nodes. JSON object with keys: Year, Base_Cap, Is_YTD_Base_Within_Cap. Base_Cap is a float, or null when EI.csv has no row for Year. Is_YTD_Base_Within_Cap is true/false, or null when it must be re-derived from document_fields/html_table and compared yourself.

Scope: The paystub under review

Scope kind: Document

Type: dict

Value:

### `cpp_qpp_cap_reference`

Definition: CRA/RQ pension annual cap reference for the payment year and province regime, preloaded before the CPP/QPP check nodes. JSON object keys: Year, Regime (CPP or QPP), Regime_Confirmed (false when Province unresolved), Base_Cap, Additional_Cap, Pensionable_Cap (floats, or null when unavailable), Is_YTD_Gross_Exceed_Pensionable_Cap, Is_YTD_Base_Within_Cap, Is_YTD_Additional_Within_Cap, Is_YTD_Combined_Within_Cap (true/false, or null — re-derive and compare yourself).

Scope: The paystub under review

Scope kind: Document

Type: dict

Value:

## Agent working memory
