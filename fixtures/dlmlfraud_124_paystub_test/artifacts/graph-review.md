# Graph Review: dlmlfraud_124_paystub

- Graph version: 1.0.0
- Nodes: 11 (1 terminal)
- Segments: 4
- Entry nodes: base_pay_check

## Routes

```mermaid
graph TD
    classDef observe fill:#E8F5E9,stroke:#4CAF50,color:#000
    classDef process fill:#E3F2FD,stroke:#2196F3,color:#000
    classDef decide fill:#FFF9C4,stroke:#FBC02D,color:#000
    base_pay_check["Current base pay check"]:::process
    current_gross_pay_check["Current gross pay check"]:::process
    ytd_gross_pay_check["YTD gross pay check"]:::process
    current_total_deductions_check["Current total deductions check"]:::process
    ytd_total_deductions_check["YTD total deductions check"]:::process
    current_net_pay_check["Current net pay check"]:::process
    ytd_net_pay_check["YTD net pay check"]:::process
    capture_expected_fields(["Capture expected paystub fields"]):::observe
    numerical_field_content_check["Numerical field content check"]:::process
    ei_annual_limit_check["EI annual limit check"]:::process
    cpp_qpp_annual_limit_check["CPP/CPP2/QPP annual limit check"]:::process
    base_pay_check --> current_gross_pay_check
    current_gross_pay_check --> ytd_gross_pay_check
    ytd_gross_pay_check --> current_total_deductions_check
    current_total_deductions_check --> ytd_total_deductions_check
    ytd_total_deductions_check --> current_net_pay_check
    current_net_pay_check --> ytd_net_pay_check
    ytd_net_pay_check --> capture_expected_fields
    capture_expected_fields --> numerical_field_content_check
    numerical_field_content_check --> ei_annual_limit_check
    ei_annual_limit_check --> cpp_qpp_annual_limit_check
```

## Nodes

| Node ID | Title | Category | Segment | Terminal | Policy refs |
| --- | --- | --- | --- | --- | --- |
| `base_pay_check` | Current base pay check | process | segment_2 | no | policy/segment_2 |
| `current_gross_pay_check` | Current gross pay check | process | segment_2 | no | policy/segment_2 |
| `ytd_gross_pay_check` | YTD gross pay check | process | segment_2 | no | policy/segment_2 |
| `current_total_deductions_check` | Current total deductions check | process | segment_2 | no | policy/segment_2 |
| `ytd_total_deductions_check` | YTD total deductions check | process | segment_2 | no | policy/segment_2 |
| `current_net_pay_check` | Current net pay check | process | segment_2 | no | policy/segment_2 |
| `ytd_net_pay_check` | YTD net pay check | process | segment_2 | no | policy/segment_2 |
| `capture_expected_fields` | Capture expected paystub fields | observe | segment_3 | no | policy/segment_3 |
| `numerical_field_content_check` | Numerical field content check | process | segment_3 | no | policy/segment_3 |
| `ei_annual_limit_check` | EI annual limit check | process | segment_4 | no | policy/segment_4 |
| `cpp_qpp_annual_limit_check` | CPP/CPP2/QPP annual limit check | process | segment_4 | yes | policy/segment_4 |

## Decide branches

_No Decide nodes._

## Predefined variables

| Variable | Definition | Scope |
| --- | --- | --- |
| `payment_date` | Paystub payment date (also shown as Advice Date), used to select the applicable CRA annual caps and reported in the cap checks. | Document ID |

