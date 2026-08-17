# Graph Review: referral_abuse_detection_v2

- Graph version: 1.0.0
- Nodes: 6 (1 terminal)
- Segments: 6
- Entry nodes: collect_risk_inputs

## Routes

```mermaid
graph TD
    classDef observe fill:#E8F5E9,stroke:#4CAF50,color:#000
    classDef process fill:#E3F2FD,stroke:#2196F3,color:#000
    classDef decide fill:#FFF9C4,stroke:#FBC02D,color:#000
    collect_risk_inputs(["Collect Risk Input Fields"]):::observe
    calculate_violation_scores["Calculate All Violation Indicator Scores"]:::process
    determine_violation_type["Determine Violation Type"]:::process
    calculate_risk_severity["Calculate Risk Severity"]:::process
    apply_enforcement_action["Apply Enforcement Action"]:::process
    emit_final_decision_xml["Emit Exact Final Decision XML"]:::process
    collect_risk_inputs --> calculate_violation_scores
    calculate_violation_scores --> determine_violation_type
    determine_violation_type --> calculate_risk_severity
    calculate_risk_severity --> apply_enforcement_action
    apply_enforcement_action --> emit_final_decision_xml
```

## Nodes

| Node ID | Title | Category | Segment | Terminal | Policy refs |
| --- | --- | --- | --- | --- | --- |
| `collect_risk_inputs` | Collect Risk Input Fields | observe | segment_inputs | no | referral_abuse_policy/segment_inputs |
| `calculate_violation_scores` | Calculate All Violation Indicator Scores | process | segment_determination | no | referral_abuse_policy/segment_determination |
| `determine_violation_type` | Determine Violation Type | process | segment_determination | no | referral_abuse_policy/segment_determination |
| `calculate_risk_severity` | Calculate Risk Severity | process | segment_determination | no | referral_abuse_policy/segment_determination |
| `apply_enforcement_action` | Apply Enforcement Action | process | segment_determination | no | referral_abuse_policy/segment_determination |
| `emit_final_decision_xml` | Emit Exact Final Decision XML | process | segment_output | yes | referral_abuse_policy/segment_output |

## Decide branches

_No Decide nodes._

