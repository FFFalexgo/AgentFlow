# Graph Review: referral_abuse_detection_v2

- Graph version: 1.0.0
- Nodes: 6 (1 terminal)
- Segments: 5
- Entry nodes: collect_investigation_evidence

## Routes

```mermaid
graph TD
    classDef observe fill:#E8F5E9,stroke:#4CAF50,color:#000
    classDef process fill:#E3F2FD,stroke:#2196F3,color:#000
    classDef decide fill:#FFF9C4,stroke:#FBC02D,color:#000
    collect_investigation_evidence(["Collect Investigation Evidence"]):::observe
    calculate_violation_scores["Calculate All Violation Scores"]:::process
    select_violation_type["Select Violation Type"]:::process
    calculate_risk_severity["Calculate Risk Severity"]:::process
    select_enforcement_action["Select Enforcement Action"]:::process
    emit_final_decision["Emit Final Decision"]:::process
    collect_investigation_evidence --> calculate_violation_scores
    calculate_violation_scores --> select_violation_type
    select_violation_type --> calculate_risk_severity
    calculate_risk_severity --> select_enforcement_action
    select_enforcement_action --> emit_final_decision
```

## Nodes

| Node ID | Title | Category | Segment | Terminal | Policy refs |
| --- | --- | --- | --- | --- | --- |
| `collect_investigation_evidence` | Collect Investigation Evidence | observe | segment_investigation | no | referral_abuse_policy/segment_investigation |
| `calculate_violation_scores` | Calculate All Violation Scores | process | segment_violation_scoring | no | referral_abuse_policy/segment_violation_scoring |
| `select_violation_type` | Select Violation Type | process | segment_violation_scoring | no | referral_abuse_policy/segment_violation_scoring |
| `calculate_risk_severity` | Calculate Risk Severity | process | segment_risk_and_action | no | referral_abuse_policy/segment_risk_and_action |
| `select_enforcement_action` | Select Enforcement Action | process | segment_risk_and_action | no | referral_abuse_policy/segment_risk_and_action |
| `emit_final_decision` | Emit Final Decision | process | segment_output | yes | referral_abuse_policy/segment_output |

## Decide branches

_No Decide nodes._

