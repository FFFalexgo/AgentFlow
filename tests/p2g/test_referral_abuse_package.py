import json
from pathlib import Path

from executor.graph import PolicyGraph


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "graph" / "referral_abuse_detection_v2"
RISK_INPUT_FIELDS = {
    "previous_violations_count",
    "last_violation_date",
    "warning_issued",
    "connected_accounts",
    "revenue_amount",
    "account_rehabilitation_status",
    "customer_complaint_count",
    "refund_rate_percentage",
}


def test_referral_abuse_collects_exact_risk_inputs_before_scoring() -> None:
    graph = PolicyGraph.load(PACKAGE)

    assert graph.entry_nodes == ("collect_risk_inputs",)
    assert graph.node("collect_risk_inputs")["next"] == [
        "calculate_violation_scores"
    ]
    assert (
        graph.node("calculate_violation_scores")["next"]
        == ["determine_violation_type"]
    )

    prompt = graph.node("collect_risk_inputs")["prompt"]
    assert "4. Input (some are optional)" in prompt
    assert "4.2 Pattern Analysis Data:" in prompt
    assert "- revenue_amount" in prompt
    assert "4.4 Historical Context Data:" in prompt
    assert "- total_lifetime_revenue" in prompt
    assert graph.node("collect_risk_inputs")["control"] == {
        "on_missing_input": "retry",
        "on_invalid_output": "retry",
        "on_error": "fail",
        "max_attempts": 2,
    }


def test_referral_abuse_risk_input_schema_is_closed_and_complete() -> None:
    overlay = json.loads(
        (PACKAGE / "overlay.json").read_text(encoding="utf-8")
    )
    state_schema = overlay["nodes"]["collect_risk_inputs"][
        "output_schema"
    ]["properties"]["state_updates"]

    assert state_schema["additionalProperties"] is False
    assert set(state_schema["required"]) == RISK_INPUT_FIELDS
    assert set(state_schema["properties"]) == RISK_INPUT_FIELDS
