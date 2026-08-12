# Graph Review: dlmlfraud_124_paystub

- Graph version: 1.0.0
- Nodes: 5 (1 terminal)
- Segments: 4
- Entry nodes: check_current_base_pay

## Routes

```mermaid
graph TD
    classDef observe fill:#E8F5E9,stroke:#4CAF50,color:#000
    classDef process fill:#E3F2FD,stroke:#2196F3,color:#000
    classDef decide fill:#FFF9C4,stroke:#FBC02D,color:#000
    check_current_base_pay["Check Current Base Pay"]:::process
    check_current_gross_pay["Check Current Gross Pay"]:::process
    capture_expected_fields(["Capture Expected Paystub Fields"]):::observe
    check_numerical_field_content["Check Numerical Field Content"]:::process
    check_ei_annual_limit["Check EI Annual Limit"]:::process
    check_current_base_pay --> check_current_gross_pay
    check_current_gross_pay --> capture_expected_fields
    capture_expected_fields --> check_numerical_field_content
    check_numerical_field_content --> check_ei_annual_limit
```

## Nodes

| Node ID | Title | Category | Segment | Terminal | Policy refs |
| --- | --- | --- | --- | --- | --- |
| `check_current_base_pay` | Check Current Base Pay | process | segment_pay_calculations | no | paystub_policy/segment_pay_calculations |
| `check_current_gross_pay` | Check Current Gross Pay | process | segment_pay_calculations | no | paystub_policy/segment_pay_calculations |
| `capture_expected_fields` | Capture Expected Paystub Fields | observe | segment_field_extraction | no | paystub_policy/segment_field_extraction |
| `check_numerical_field_content` | Check Numerical Field Content | process | segment_field_extraction | no | paystub_policy/segment_field_extraction |
| `check_ei_annual_limit` | Check EI Annual Limit | process | segment_ei_cap | yes | paystub_policy/segment_ei_cap |

## Decide branches

_No Decide nodes._

## Predefined variables

| Variable | Definition | Scope |
| --- | --- | --- |
| `payment_date` | Payment date, which may be labeled Advice Date, captured from the paystub and used to select the applicable CRA EI annual limit. | Document ID |
| `year_to_date_ei` | Year-to-date employee EI deduction captured from the paystub. | Document ID |
| `current_ei` | Current-pay-period employee EI deduction captured from the paystub. | Document ID |

