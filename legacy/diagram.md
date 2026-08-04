# Paystub Checks (DLMLFRAUD-124-PAYSTUB) – SOPStruct Diagram

Source: `policy.md`

- 27 nodes (23 checks + 1 decision + 3 terminals), 26 edges, 7 segments.
- Every check node carries the extra fields `enabled` and `implemented`.
- Ticket numbers from the policy are intentionally excluded.
- Not-yet-implemented checks: `1.2` French localization, `4.8` negative/parenthetical deductions, `5.1` deposit business-day.

```mermaid
graph TD

classDef infoProc fill:#B3F2FD,color:#000,stroke:#2196F3
classDef decision fill:#FFF9C4,color:#000,stroke:#FFC107
classDef terminal fill:#FFCDD2,color:#000,stroke:#F44336

C11["1.1 Side-by-side"]:::infoProc --> C12["1.2 French localization"]:::infoProc
C12 --> C21["2.1 Gov suppression"]:::infoProc --> C22["2.2 Skip blank pages"]:::infoProc --> C23["2.3 Remove CPP2"]:::infoProc
C23 --> C31["3.1 Expected fields"]:::infoProc --> C32["3.2 Numerical content"]:::infoProc --> C33["3.3 Payment date alias"]:::infoProc --> C34["3.4 Valid pay types"]:::infoProc
C34 --> C41["4.1 Base pay"]:::infoProc --> C42["4.2 Gross"]:::infoProc --> C43["4.3 YTD gross"]:::infoProc --> C44["4.4 Deductions"]:::infoProc --> C45["4.5 YTD deductions"]:::infoProc
C45 --> C46["4.6 Net pay"]:::infoProc --> C47["4.7 YTD net"]:::infoProc --> C48["4.8 Neg/parenth."]:::infoProc --> C49["4.9 Sick adj"]:::infoProc --> C410["4.10 Multi-page"]:::infoProc
C410 --> C411["4.11 EI cap"]:::infoProc --> C412["4.12 CPP/QPP cap"]:::infoProc
C412 --> C51["5.1 Business day"]:::infoProc --> C61["6.1 Static net pay"]:::infoProc
C61 --> D{"Final disposition"}:::decision
D -->|Reject-level failed| R(["Reject"]):::terminal
D -->|Suspicious-level failed| S(["Suspicious"]):::terminal
D -->|None failed| CL(["Clear"]):::terminal
```

## Node summary

| Node | Section | Failure disposition | Enabled | Implemented |
|------|---------|---------------------|---------|-------------|
| check_1_1_side_by_side | 1.1 | Suspicious \| Reject | yes | yes |
| check_1_2_french_localization | 1.2 | Suspicious \| Reject | yes | no |
| check_2_1_gov_suppression | 2.1 | Suspicious \| Reject | yes | yes |
| check_2_2_skip_blank_pages | 2.2 | Suspicious \| Reject | yes | yes |
| check_2_3_remove_cpp2 | 2.3 | Suspicious \| Reject | yes | yes |
| check_3_1_expected_fields | 3.1 | Suspicious | yes | yes |
| check_3_2_numerical_content | 3.2 | Suspicious | yes | yes |
| check_3_3_payment_date_alias | 3.3 | Suspicious \| Reject | yes | yes |
| check_3_4_valid_pay_types | 3.4 | Suspicious | yes | yes |
| check_4_1_current_base_pay | 4.1 | Suspicious | yes | yes |
| check_4_2_current_gross_pay | 4.2 | Suspicious | yes | yes |
| check_4_3_ytd_gross_pay | 4.3 | Suspicious | yes | yes |
| check_4_4_current_total_deductions | 4.4 | Suspicious | yes | yes |
| check_4_5_ytd_total_deductions | 4.5 | Suspicious | yes | yes |
| check_4_6_current_net_pay | 4.6 | Suspicious | yes | yes |
| check_4_7_ytd_net_pay | 4.7 | Suspicious | yes | yes |
| check_4_8_negative_parenthetical | 4.8 | Suspicious \| Reject | yes | no |
| check_4_9_sick_adjustment | 4.9 | Suspicious | yes | yes |
| check_4_10_multi_page_aggregation | 4.10 | Suspicious \| Reject | yes | yes |
| check_4_11_ei_annual_limit | 4.11 | Suspicious | yes | yes |
| check_4_12_cpp_qpp_annual_limit | 4.12 | Suspicious | yes | yes |
| check_5_1_deposit_business_day | 5.1 | Suspicious \| Reject | yes | no |
| check_6_1_static_net_pay | 6.1 | Suspicious | yes | yes |
| final_decision | Decision Logic | – | yes | yes |
| end_reject | Decision Logic | – | yes | yes |
| end_suspicious | Decision Logic | – | yes | yes |
| end_clear | Decision Logic | – | yes | yes |
