"""Audit referral-abuse v2 graph logic against its authoritative SOP."""

import argparse
import json
import re
from pathlib import Path
from typing import Any


EXPECTED_ROUTES = {
    "collect_risk_inputs": ["calculate_violation_scores"],
    "calculate_violation_scores": ["determine_violation_type"],
    "determine_violation_type": ["calculate_risk_severity"],
    "calculate_risk_severity": ["apply_enforcement_action"],
    "apply_enforcement_action": ["emit_final_decision_xml"],
    "emit_final_decision_xml": [],
}
REQUIRED_PROMPT_SNIPPETS = {
    "collect_risk_inputs": [
        "- previous_violations_count (number of past violations)",
        "- last_violation_date (ISO timestamp of most recent violation, null if none)",
        "- warning_issued (boolean, whether account received prior warning)",
        "- connected_accounts",
        "- revenue_amount",
        "- account_rehabilitation_status (Active/Probation/None)",
        "- customer_complaint_count",
        "- refund_rate_percentage",
    ],
    "calculate_violation_scores": [
        "- address_validity is false (+1)",
        "- connected_accounts >= 15 (+1)",
        "- registration_burst_detected is true (+2)",
        "Score >= 4 → Abusive Account Creation",
        "- referral_source_quality is \"Low\" or \"Medium\" (+1)",
        "Score >= 4 → Misleading Ad Copy",
        "- connected_accounts > 0 AND connected_accounts < 15 (+1)",
        "Score >= 3 → Personal Orders (Related)",
        "- account_age_days < 30 AND connected_accounts >= 15 (+2)",
        "Score >= 4 → Temporal Fraud Pattern",
        "- customer_complaint_count <= 2 (+1)",
        "Score >= 6 → No Violation",
    ],
    "determine_violation_type": [
        "STEP 2: Determine violation type based on HIGHEST score",
        "- If multiple scores >= threshold, choose the highest",
        "- If no score meets threshold → INCONCLUSIVE",
        "- If tied scores → Use priority order: Temporal Fraud > Abusive Account Creation > Misleading Ad Copy > Personal Orders",
    ],
    "calculate_risk_severity": [
        "revenue_amount > 5000",
        "previous_violations_count >= 2",
        "previous_violations_count >= 1 AND warning_issued is true",
        "customer_complaint_count > 10",
        "revenue_amount > 1000 AND revenue_amount <= 5000",
        "previous_violations_count == 1",
        "connected_accounts >= 25",
        "refund_rate_percentage > 40",
        "revenue_amount > 100 AND revenue_amount <= 1000",
        "account_rehabilitation_status is \"Probation\"",
        "connected_accounts >= 15 AND connected_accounts < 25",
        "- All other violation cases not meeting above criteria",
    ],
    "apply_enforcement_action": [
        "CRITICAL Risk → \"Permanent Account Closure\"",
        "HIGH Risk → \"Account Closure\"",
        "MEDIUM Risk → \"Temporary Suspension\"",
        "LOW Risk → \"Warning Issued\"",
        "CRITICAL Risk → \"Account Closure\"",
        "HIGH Risk → \"Temporary Suspension\"",
        "MEDIUM Risk → \"Warning Issued\"",
        "LOW Risk → \"No Action\"",
        "- Always → \"No Action\"",
        "- If previous_violations_count > 0 → \"Manual Review Required\"",
        "- Otherwise → \"Inconclusive\"",
    ],
    "emit_final_decision_xml": [
        "<final_decision>{enforcement_action}</final_decision>",
        "permanent account closure",
        "account closure",
        "temporary suspension",
        "warning issued",
        "no action",
        "manual review required",
        "inconclusive",
    ],
}


def main() -> None:
    """Run the audit and write a machine-readable report."""

    parser = argparse.ArgumentParser()
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--plan", required=True, type=Path)
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()

    report = audit(args.policy, args.plan, args.package)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if report["status"] != "pass_with_policy_ambiguities":
        raise SystemExit(1)


def audit(policy_path: Path, plan_path: Path, package: Path) -> dict[str, Any]:
    """Return source, topology, and policy-logic audit findings."""

    policy_bytes = policy_path.read_bytes()
    policy_text = policy_path.read_text(encoding="utf-8")
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    graph = json.loads((package / "graph.json").read_text(encoding="utf-8"))
    nodes = graph["nodes"]

    source_items_match = all(
        item["text"] in policy_text for item in plan["source_items"]
    )
    node_item_ids = {
        item_id
        for node in plan["target_nodes"]
        for item_id in node["source_item_ids"]
    }
    required_item_ids = {
        item["source_item_id"]
        for item in plan["source_items"]
        if item["disposition"] == "node"
    }
    prompt_findings: dict[str, list[str]] = {}
    for node_id, snippets in REQUIRED_PROMPT_SNIPPETS.items():
        prompt = _normalize(nodes[node_id]["prompt"])
        prompt_findings[node_id] = [
            snippet for snippet in snippets if _normalize(snippet) not in prompt
        ]

    actual_routes = {
        node_id: node.get("next", []) for node_id, node in nodes.items()
    }
    checks = {
        "package_policy_is_byte_exact": (package / "policy.md").read_bytes()
        == policy_bytes,
        "all_source_items_are_verbatim_policy_text": source_items_match,
        "all_node_source_items_are_covered": required_item_ids <= node_item_ids,
        "all_required_logic_is_present": not any(prompt_findings.values()),
        "routing_is_linear_and_expected": actual_routes == EXPECTED_ROUTES,
        "no_decide_routing_logic_added": all(
            node["category"] != "decide" for node in nodes.values()
        ),
        "no_skills_or_knowledge_added": all(
            not node["skills"] and not node["knowledge_refs"]
            for node in nodes.values()
        ),
        "package_has_no_memory_template": not (package / "memory.md").exists(),
        "review_status_is_generated": plan["review_status"] == "generated",
        "graph_has_no_needs_review_path": "needs_review"
        not in json.dumps(graph),
        "collection_retries_missing_input_once": (
            nodes["collect_risk_inputs"]["control"]["on_missing_input"]
            == "retry"
            and nodes["collect_risk_inputs"]["control"]["max_attempts"] == 2
        ),
        "other_missing_inputs_and_all_errors_fail_explicitly": (
            all(
                node["control"]["on_missing_input"] == "fail"
                for node_id, node in nodes.items()
                if node_id != "collect_risk_inputs"
            )
            and all(
                node["control"]["on_error"] == "fail"
                for node in nodes.values()
            )
        ),
    }
    passed = all(checks.values())
    return {
        "status": "pass_with_policy_ambiguities" if passed else "fail",
        "checks": checks,
        "missing_prompt_logic": prompt_findings,
        "graph_hash": json.loads(
            (plan_path.parent / "generation-report.json").read_text(
                encoding="utf-8"
            )
        )["graph_hash"],
        "unresolved_policy_ambiguities": plan["warnings"],
    }


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip().lower())


if __name__ == "__main__":
    main()
