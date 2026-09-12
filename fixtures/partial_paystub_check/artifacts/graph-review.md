# Graph Review: partial_paystub_check

- Graph version: 1.0.0
- Nodes: 5 (1 terminal)
- Segments: 3
- Entry nodes: check_current_base_pay

## Routes

```mermaid
graph TD
    classDef observe fill:#E8F5E9,stroke:#4CAF50,color:#000
    classDef process fill:#E3F2FD,stroke:#2196F3,color:#000
    classDef decide fill:#FFF9C4,stroke:#FBC02D,color:#000
    check_current_base_pay["Check current base pay"]:::process
    check_current_gross_pay["Check current gross pay"]:::process
    extract_expected_fields(["Extract expected paystub fields"]):::observe
    check_numerical_field_content["Check numerical field content"]:::process
    check_ei_annual_limit["Check EI annual limit"]:::process
    check_current_base_pay --> check_current_gross_pay
    check_current_gross_pay --> extract_expected_fields
    extract_expected_fields --> check_numerical_field_content
    check_numerical_field_content --> check_ei_annual_limit
```

## Nodes

| Node ID | Title | Category | Segment | Terminal | Policy refs |
| --- | --- | --- | --- | --- | --- |
| `check_current_base_pay` | Check current base pay | process | pay_calculations | no | partial_paystub_check/pay_calculations |
| `check_current_gross_pay` | Check current gross pay | process | pay_calculations | no | partial_paystub_check/pay_calculations |
| `extract_expected_fields` | Extract expected paystub fields | observe | field_extraction | no | partial_paystub_check/field_extraction |
| `check_numerical_field_content` | Check numerical field content | process | field_extraction | no | partial_paystub_check/field_extraction |
| `check_ei_annual_limit` | Check EI annual limit | process | government_deduction_caps | yes | partial_paystub_check/government_deduction_caps |

## Decide branches

_No Decide nodes._

## Predefined variables

| Variable | Definition | Scope |
| --- | --- | --- |
| `current_ei` | The Current EI deduction value captured from the paystub during expected-field extraction; blank when the field is absent. | document |
| `year_to_date_ei` | The YTD EI deduction value captured from the paystub during expected-field extraction; blank when the field is absent. | document |

