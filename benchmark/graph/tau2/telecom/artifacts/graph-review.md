# Graph Review: telecom_policy

- Graph version: 1.0.0
- Nodes: 13 (10 terminal)
- Segments: 3
- Entry nodes: identify_customer_and_request

## Routes

```mermaid
graph TD
    classDef observe fill:#E8F5E9,stroke:#4CAF50,color:#000
    classDef process fill:#E3F2FD,stroke:#2196F3,color:#000
    classDef decide fill:#FFF9C4,stroke:#FBC02D,color:#000
    identify_customer_and_request(["Identify customer and request"]):::observe
    route_request{"Route telecom request"}:::decide
    pay_overdue_bill["Pay overdue bill"]:::process
    handle_line_suspension["Handle line suspension"]:::process
    refuel_data["Refuel line data"]:::process
    change_plan["Change line plan"]:::process
    enable_roaming["Handle data roaming"]:::process
    deny_request["Deny prohibited request"]:::process
    transfer_unsupported_request["Transfer unsupported request"]:::process
    classify_technical_issue{"Classify technical issue"}:::decide
    troubleshoot_no_service["Troubleshoot no service"]:::process
    troubleshoot_mobile_data["Troubleshoot mobile data"]:::process
    troubleshoot_mms["Troubleshoot MMS"]:::process
    identify_customer_and_request --> route_request
    route_request -->|overdue_payment| pay_overdue_bill
    route_request -->|line_suspension| handle_line_suspension
    route_request -->|data_refueling| refuel_data
    route_request -->|plan_change| change_plan
    route_request -->|data_roaming| enable_roaming
    route_request -->|technical_support| classify_technical_issue
    route_request -->|against_policy| deny_request
    route_request -->|unsupported| transfer_unsupported_request
    classify_technical_issue -->|no_service_or_multiple| troubleshoot_no_service
    classify_technical_issue -->|mobile_data| troubleshoot_mobile_data
    classify_technical_issue -->|mms| troubleshoot_mms
```

## Nodes

| Node ID | Title | Category | Segment | Terminal | Policy refs |
| --- | --- | --- | --- | --- | --- |
| `identify_customer_and_request` | Identify customer and request | observe | general_policy | no | telecom_policy/general_policy |
| `route_request` | Route telecom request | decide | general_policy | no | telecom_policy/general_policy |
| `pay_overdue_bill` | Pay overdue bill | process | general_policy | yes | telecom_policy/general_policy |
| `handle_line_suspension` | Handle line suspension | process | general_policy | yes | telecom_policy/general_policy |
| `refuel_data` | Refuel line data | process | general_policy | yes | telecom_policy/general_policy |
| `change_plan` | Change line plan | process | general_policy | yes | telecom_policy/general_policy |
| `enable_roaming` | Handle data roaming | process | general_policy | yes | telecom_policy/general_policy |
| `deny_request` | Deny prohibited request | process | general_policy | yes | telecom_policy/general_policy |
| `transfer_unsupported_request` | Transfer unsupported request | process | general_policy | yes | telecom_policy/general_policy |
| `classify_technical_issue` | Classify technical issue | decide | technical_workflow | no | telecom_policy/general_policy, telecom_policy/technical_workflow, telecom_policy/technical_manual |
| `troubleshoot_no_service` | Troubleshoot no service | process | technical_workflow | yes | telecom_policy/general_policy, telecom_policy/technical_workflow, telecom_policy/technical_manual |
| `troubleshoot_mobile_data` | Troubleshoot mobile data | process | technical_workflow | yes | telecom_policy/general_policy, telecom_policy/technical_workflow, telecom_policy/technical_manual |
| `troubleshoot_mms` | Troubleshoot MMS | process | technical_workflow | yes | telecom_policy/general_policy, telecom_policy/technical_workflow, telecom_policy/technical_manual |

## Decide branches

| Decide node | Outcome | Description | Next |
| --- | --- | --- | --- |
| `route_request` | `overdue_payment` | The user requests payment of an overdue bill. | pay_overdue_bill |
| `route_request` | `line_suspension` | The user requests help with a suspended line. | handle_line_suspension |
| `route_request` | `data_refueling` | The user requests additional data for a line. | refuel_data |
| `route_request` | `plan_change` | The user requests plan options or a plan change. | change_plan |
| `route_request` | `data_roaming` | The user is outside the home network and makes a standalone request to check or enable roaming, without reporting a no-service, data, or MMS symptom. | enable_roaming |
| `route_request` | `technical_support` | The user reports no service, unavailable or slow mobile data, or MMS trouble, including while traveling. | classify_technical_issue |
| `route_request` | `against_policy` | Evidence establishes that the request conflicts with the telecom policy. | deny_request |
| `route_request` | `unsupported` | Evidence establishes that the request cannot be handled with the available policy actions. | transfer_unsupported_request |
| `classify_technical_issue` | `no_service_or_multiple` | No service is reported, or multiple issues require basic connectivity first. | troubleshoot_no_service |
| `classify_technical_issue` | `mobile_data` | Unavailable or slow cellular data is reported without a preceding no-service issue. | troubleshoot_mobile_data |
| `classify_technical_issue` | `mms` | MMS failure is reported without a preceding basic-connectivity issue. | troubleshoot_mms |

## Predefined variables

| Variable | Definition | Scope |
| --- | --- | --- |
| `customer_id` | Verified customer ID when a customer lookup applies. | execution |
| `phone_number` | User-provided or verified phone number for the target line when a line action applies. | execution |
| `requested_service` | The user's requested telecom service or reported technical symptom. | execution |
| `max_refuel_gb` | Maximum data amount that may be refueled, in GB. | policy |
| `transfer_message` | Exact message sent after transfer_to_human_agents succeeds in a separate turn. | policy |

