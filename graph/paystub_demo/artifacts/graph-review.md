# Graph Review: paystub_standard

- Graph version: 1.0.0
- Nodes: 11 (1 terminal)
- Segments: 5
- Entry nodes: current_base_pay_check

## Routes

```mermaid
graph TD
    classDef observe fill:#E8F5E9,stroke:#4CAF50,color:#000
    classDef process fill:#E3F2FD,stroke:#2196F3,color:#000
    classDef decide fill:#FFF9C4,stroke:#FBC02D,color:#000
    current_base_pay_check["Current base pay check"]:::process
    current_gross_pay_check["Current gross pay check"]:::process
    ytd_gross_pay_check["YTD gross pay check"]:::process
    current_total_deductions_check["Current total deductions check"]:::process
    ytd_total_deductions_check["YTD total deductions check"]:::process
    current_net_pay_check["Current net pay check"]:::process
    ytd_net_pay_check["YTD net pay check"]:::process
    expected_fields_check["Expected fields check"]:::process
    numerical_fields_check["Numerical fields check"]:::process
    ei_check["EI annual limit check"]:::process
    cpp_check["CPP/QPP annual limit check"]:::process
    current_base_pay_check --> current_gross_pay_check
    current_gross_pay_check --> ytd_gross_pay_check
    ytd_gross_pay_check --> current_total_deductions_check
    current_total_deductions_check --> ytd_total_deductions_check
    ytd_total_deductions_check --> current_net_pay_check
    current_net_pay_check --> ytd_net_pay_check
    ytd_net_pay_check --> expected_fields_check
    expected_fields_check --> numerical_fields_check
    numerical_fields_check --> ei_check
    ei_check --> cpp_check
```

## Nodes

| Node ID | Title | Category | Segment | Terminal | Policy refs |
| --- | --- | --- | --- | --- | --- |
| `current_base_pay_check` | Current base pay check | process | segment_3 | no | policy/segment_3 |
| `current_gross_pay_check` | Current gross pay check | process | segment_3 | no | policy/segment_3 |
| `ytd_gross_pay_check` | YTD gross pay check | process | segment_3 | no | policy/segment_3 |
| `current_total_deductions_check` | Current total deductions check | process | segment_3 | no | policy/segment_3 |
| `ytd_total_deductions_check` | YTD total deductions check | process | segment_3 | no | policy/segment_3 |
| `current_net_pay_check` | Current net pay check | process | segment_3 | no | policy/segment_3 |
| `ytd_net_pay_check` | YTD net pay check | process | segment_3 | no | policy/segment_3 |
| `expected_fields_check` | Expected fields check | process | segment_4 | no | policy/segment_4 |
| `numerical_fields_check` | Numerical fields check | process | segment_4 | no | policy/segment_4 |
| `ei_check` | EI annual limit check | process | segment_5 | no | policy/segment_5 |
| `cpp_check` | CPP/QPP annual limit check | process | segment_5 | yes | policy/segment_5 |

## Decide branches

_No Decide nodes._

## Predefined variables

| Variable | Definition | Scope |
| --- | --- | --- |
| `page_map` | Mapping of page keys to their image and OCR file paths within the request documents. | document |
| `html_table` | The paystub image content converted to HTML table format, enabling agents to clearly read and parse the structured tabular data. | document |
| `document_fields` | Fields extracted from the paystub document by the pre-run hook. JSON object with keys: Employer_Name, Employee_Address, Current_Regular_Pay, YTD_Regular_Pay, Pay_Date, Start_Date, End_Date, YTD_CPP_QPP, Current_CPP_QPP, YTD_EI, Current_EI. A field set to "" means it was not found in the source. | document |

