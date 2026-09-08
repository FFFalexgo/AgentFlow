# Graph Review: retail_agent_policy

- Graph version: 1.0.0
- Nodes: 1 (1 terminal)
- Segments: 6
- Entry nodes: handle_retail_requests

## Routes

```mermaid
graph TD
    classDef observe fill:#E8F5E9,stroke:#4CAF50,color:#000
    classDef process fill:#E3F2FD,stroke:#2196F3,color:#000
    classDef decide fill:#FFF9C4,stroke:#FBC02D,color:#000
    handle_retail_requests["Handle authenticated retail conversation"]:::process
```

## Nodes

| Node ID | Title | Category | Segment | Terminal | Policy refs |
| --- | --- | --- | --- | --- | --- |
| `handle_retail_requests` | Handle authenticated retail conversation | process | scope_identity | yes | retail_policy/scope_identity, retail_policy/domain_model, retail_policy/cancel_pending, retail_policy/modify_pending, retail_policy/return_delivered, retail_policy/exchange_delivered |

## Decide branches

_No Decide nodes._

## Predefined variables

_No predefined variables._

