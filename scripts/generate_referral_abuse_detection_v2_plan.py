"""Generate the source-grounded authoring plan for referral-abuse v2."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


CONTROL = {
    "on_missing_input": "fail",
    "on_invalid_output": "retry",
    "on_error": "fail",
    "max_attempts": 2,
}


def main() -> None:
    """Build a policy2graph authoring plan from a prepared context."""

    parser = argparse.ArgumentParser()
    parser.add_argument("context", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()

    context = json.loads(args.context.read_text(encoding="utf-8"))
    plan = build_plan(context)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(plan, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def build_plan(context: dict[str, Any]) -> dict[str, Any]:
    """Return the semantic authoring plan without changing policy logic."""

    text = context["policy_text"]
    metadata = context["metadata"]
    segments = [
        _segment(
            "segment_overview",
            "Purpose, definitions, and inputs",
            "1. Purpose",
            "5. Main Procedure",
            _between(text, "1. Purpose", "5. Main Procedure"),
        ),
        _segment(
            "segment_investigation",
            "Investigation and evidence collection",
            "5. Main Procedure",
            "5.7 Determine Risk Severity and Enforcement Action",
            _between(
                text,
                "5. Main Procedure",
                "5.7 Determine Risk Severity and Enforcement Action",
            ),
        ),
        _segment(
            "segment_violation_scoring",
            "Violation scoring and type selection",
            "5.7 Determine Risk Severity and Enforcement Action",
            "STEP 3: Calculate Risk Severity Level",
            _between(
                text,
                "5.7 Determine Risk Severity and Enforcement Action",
                "STEP 3: Calculate Risk Severity Level",
            ),
        ),
        _segment(
            "segment_risk_and_action",
            "Risk severity and enforcement mapping",
            "STEP 3: Calculate Risk Severity Level",
            "6. Output",
            _between(text, "STEP 3: Calculate Risk Severity Level", "6. Output"),
        ),
        _segment(
            "segment_output",
            "Final decision output",
            "6. Output",
            "end of policy",
            text[text.index("6. Output") :],
        ),
    ]

    items = [
        _item(
            "item_purpose_scope",
            "segment_overview",
            _between(text, "1. Purpose", "3. Definitions").strip(),
            "descriptive",
        ),
        _item(
            "item_definitions",
            "segment_overview",
            _between(text, "3. Definitions", "4. Input (some are optional)").strip(),
            "info",
            [
                "collect_investigation_evidence",
                "calculate_violation_scores",
                "select_violation_type",
                "calculate_risk_severity",
                "select_enforcement_action",
            ],
        ),
        _item(
            "item_inputs",
            "segment_overview",
            _between(text, "4. Input (some are optional)", "5. Main Procedure").strip(),
            "info",
            ["collect_investigation_evidence"],
        ),
        _item(
            "item_account_investigation",
            "segment_investigation",
            _between(text, "5.1 Account Investigation Process", "5.2 Temporal Pattern Analysis (NEW)").strip(),
            "node",
        ),
        _item(
            "item_temporal_analysis",
            "segment_investigation",
            _between(text, "5.2 Temporal Pattern Analysis (NEW)", "5.3 Account Relations Investigation").strip(),
            "node",
        ),
        _item(
            "item_relations_investigation",
            "segment_investigation",
            _between(text, "5.3 Account Relations Investigation", "5.4 Traffic Analysis Report Review").strip(),
            "node",
        ),
        _item(
            "item_traffic_review",
            "segment_investigation",
            _between(text, "5.4 Traffic Analysis Report Review", "5.5 Historical Context Review (NEW)").strip(),
            "node",
        ),
        _item(
            "item_history_review",
            "segment_investigation",
            _between(text, "5.5 Historical Context Review (NEW)", "5.6 Document Investigation Findings").strip(),
            "node",
        ),
        _item(
            "item_document_findings",
            "segment_investigation",
            _between(
                text,
                "5.6 Document Investigation Findings",
                "5.7 Determine Risk Severity and Enforcement Action",
            ).strip(),
            "node",
        ),
        _item(
            "item_boolean_rule",
            "segment_violation_scoring",
            _between(
                text,
                "IMPORTANT: Boolean fields",
                "Abusive Account Creation Score",
            ).strip(),
            "info",
            ["calculate_violation_scores"],
        ),
        _item(
            "item_abusive_score",
            "segment_violation_scoring",
            _between(text, "Abusive Account Creation Score", "Misleading Ad Copy Score").strip(),
            "node",
        ),
        _item(
            "item_misleading_score",
            "segment_violation_scoring",
            _between(text, "Misleading Ad Copy Score", "Personal Orders Score").strip(),
            "node",
        ),
        _item(
            "item_personal_score",
            "segment_violation_scoring",
            _between(text, "Personal Orders Score", "Temporal Fraud Score").strip(),
            "node",
        ),
        _item(
            "item_temporal_score",
            "segment_violation_scoring",
            _between(text, "Temporal Fraud Score", "No Violation Score").strip(),
            "node",
        ),
        _item(
            "item_no_violation_score",
            "segment_violation_scoring",
            _between(text, "No Violation Score", "STEP 2: Determine violation type").strip(),
            "node",
        ),
        _item(
            "item_type_selection",
            "segment_violation_scoring",
            _between(
                text,
                "STEP 2: Determine violation type",
                "STEP 3: Calculate Risk Severity Level",
            ).strip(),
            "node",
        ),
        _item(
            "item_risk_severity",
            "segment_risk_and_action",
            _between(
                text,
                "STEP 3: Calculate Risk Severity Level",
                "STEP 4: Apply enforcement action",
            ).strip(),
            "node",
        ),
        _item(
            "item_action_mapping",
            "segment_risk_and_action",
            _between(text, "STEP 4: Apply enforcement action", "6. Output").strip(),
            "node",
        ),
        _item(
            "item_output_format",
            "segment_output",
            _between(text, "6. Output", "CRITICAL:").strip(),
            "node",
        ),
        _item(
            "item_final_checks",
            "segment_output",
            text[text.index("CRITICAL:") :].strip(),
            "node",
        ),
    ]

    nodes = [
        _node(
            "collect_investigation_evidence",
            "segment_investigation",
            [
                "item_account_investigation",
                "item_temporal_analysis",
                "item_relations_investigation",
                "item_traffic_review",
                "item_history_review",
                "item_document_findings",
            ],
            "Collect Investigation Evidence",
            "observe",
            _grounded_prompt(
                items,
                [
                    "item_account_investigation",
                    "item_temporal_analysis",
                    "item_relations_investigation",
                    "item_traffic_review",
                    "item_history_review",
                    "item_document_findings",
                    "item_definitions",
                    "item_inputs",
                ],
                "Execute the quoted Policy requirements and report the collected case evidence.",
            ),
            (
                "Return one complete factual summary containing every available input field, "
                "the results of all account, traffic, temporal, relationship, history, and "
                "financial checks, the gathered evidence, and ticket decision. Include at least "
                "one evidence reference and identify the evidence source for each fact. "
                "Do not calculate violation scores, "
                "risk severity, or enforcement action, and do not return an outcome."
            ),
            _node_result_schema("observe"),
            ["calculate_violation_scores"],
        ),
        _node(
            "calculate_violation_scores",
            "segment_violation_scoring",
            [
                "item_abusive_score",
                "item_misleading_score",
                "item_personal_score",
                "item_temporal_score",
                "item_no_violation_score",
            ],
            "Calculate All Violation Scores",
            "process",
            _grounded_prompt(
                items,
                [
                    "item_abusive_score",
                    "item_misleading_score",
                    "item_personal_score",
                    "item_temporal_score",
                    "item_no_violation_score",
                    "item_definitions",
                    "item_boolean_rule",
                ],
                "Apply every quoted scoring rule to the injected case state.",
            ),
            (
                "Return a summary listing every indicator as true or false, its exact weight, "
                "and the arithmetic totals for Abusive Account Creation, Misleading Ad Copy, "
                "Personal Orders, Temporal Fraud, and No Violation. State which scores meet "
                "their thresholds. Do not choose the "
                "violation type, calculate risk, select an "
                "action, or return an outcome."
            ),
            _node_result_schema(
                "process",
                state_properties={
                    "abusive_account_creation_score": _integer_score(8),
                    "misleading_ad_copy_score": _integer_score(6),
                    "personal_orders_score": _integer_score(5),
                    "temporal_fraud_score": _integer_score(6),
                    "no_violation_score": _integer_score(9),
                },
                required_state=[
                    "abusive_account_creation_score",
                    "misleading_ad_copy_score",
                    "personal_orders_score",
                    "temporal_fraud_score",
                    "no_violation_score",
                ],
            ),
            ["select_violation_type"],
        ),
        _node(
            "select_violation_type",
            "segment_violation_scoring",
            ["item_type_selection"],
            "Select Violation Type",
            "process",
            _grounded_prompt(
                items,
                ["item_type_selection", "item_definitions"],
                "Select the violation type exactly as required by the quoted Policy.",
            ),
            (
                "Return a summary with all qualifying scores, the highest-score comparison, any "
                "applied policy tie priority, and exactly one selected violation type. Do not "
                "calculate risk or action and do not "
                "return an outcome."
            ),
            _node_result_schema(
                "process",
                state_properties={
                    "violation_type": {
                        "type": "string",
                        "enum": [
                            "Abusive Account Creation",
                            "Misleading Ad Copy",
                            "Personal Orders (Related)",
                            "Temporal Fraud",
                            "No Violation",
                            "INCONCLUSIVE",
                        ],
                    }
                },
                required_state=["violation_type"],
            ),
            ["calculate_risk_severity"],
        ),
        _node(
            "calculate_risk_severity",
            "segment_risk_and_action",
            ["item_risk_severity"],
            "Calculate Risk Severity",
            "process",
            _grounded_prompt(
                items,
                ["item_risk_severity", "item_definitions"],
                "Calculate risk severity exactly as required by the quoted Policy.",
            ),
            (
                "Return a summary stating whether risk is applicable, every evaluated risk "
                "condition, and the selected policy risk severity when applicable. "
                "Do not select an enforcement action or return an outcome."
            ),
            _node_result_schema(
                "process",
                state_properties={
                    "fraud_indicator_level": {
                        "type": "string",
                        "enum": ["CRITICAL", "HIGH", "MEDIUM", "LOW"],
                    }
                },
            ),
            ["select_enforcement_action"],
        ),
        _node(
            "select_enforcement_action",
            "segment_risk_and_action",
            ["item_action_mapping"],
            "Select Enforcement Action",
            "process",
            _grounded_prompt(
                items,
                ["item_action_mapping", "item_definitions"],
                "Select exactly one enforcement action from the quoted Policy mapping.",
            ),
            (
                "Return a summary containing the selected violation type, risk severity when "
                "applicable, the exact matching policy row, and exactly one allowed enforcement "
                "action. Do not return an outcome."
            ),
            _node_result_schema(
                "process",
                state_properties={
                    "enforcement_action": {
                        "type": "string",
                        "enum": [
                            "Permanent Account Closure",
                            "Account Closure",
                            "Temporary Suspension",
                            "Warning Issued",
                            "No Action",
                            "Manual Review Required",
                            "Inconclusive",
                        ],
                    }
                },
                required_state=["enforcement_action"],
            ),
            ["emit_final_decision"],
        ),
        _node(
            "emit_final_decision",
            "segment_output",
            ["item_output_format", "item_final_checks"],
            "Emit Final Decision",
            "process",
            _grounded_prompt(
                items,
                ["item_output_format", "item_final_checks"],
                "Verify the injected results and emit the final decision exactly as quoted.",
            ),
            (
                "Return only one XML tag in the summary, with no other text: "
                "<final_decision>{enforcement_action}</final_decision>. The value must exactly "
                "match the policy-selected action. Do not return an outcome."
            ),
            _node_result_schema(
                "process",
                summary_pattern=(
                    "^<final_decision>(Permanent Account Closure|Account Closure|"
                    "Temporary Suspension|Warning Issued|No Action|"
                    "Manual Review Required|Inconclusive)</final_decision>$"
                ),
            ),
            [],
        ),
    ]

    return {
        "plan_metadata": {
            "policy_id": metadata["policy_id"],
            "graph_id": metadata["graph_id"],
            "graph_version": metadata["graph_version"],
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "model": "gpt-5.6-luna",
            "reasoning_effort": "high",
        },
        "policy_sources": {
            "referral_abuse_policy": {
                "title": "Referral Abuse Detection v2 SOP",
                "version": metadata["policy_version"],
                "uri": metadata["source_uri"],
            }
        },
        "segments": segments,
        "source_items": items,
        "target_nodes": nodes,
        "entry_nodes": ["collect_investigation_evidence"],
        "topology_transformations": [
            {
                "kind": "absorb",
                "description": (
                    "Absorbed the policy's account, temporal, relationship, traffic, history, "
                    "financial, and documentation investigations into one evidence-collection "
                    "node because the runtime does not support parallel fan-out and all findings "
                    "feed the same scoring calculation. No condition or threshold was changed."
                ),
                "affected_node_ids": ["collect_investigation_evidence"],
            },
            {
                "kind": "serialize",
                "description": (
                    "Serialized evidence collection, all-score calculation, violation-type "
                    "selection, risk calculation, action mapping, and XML output in the exact "
                    "policy dependency order."
                ),
                "affected_node_ids": [node["node_id"] for node in nodes],
            },
        ],
        "warnings": [
            {
                "code": "missing_90_day_reference_date",
                "message": (
                    "The CRITICAL rule uses 'last_violation_date within 90 days' but the policy "
                    "does not define the decision-time reference date. The graph must not use "
                    "the system date or invent one."
                ),
            },
            {
                "code": "ambiguous_ticket_rule",
                "message": (
                    "The ticket instruction refers to total-earnings thresholds and Legal, PR, "
                    "or Brand Safety concerns without defining a complete ticket threshold or "
                    "concern test."
                ),
            },
            {
                "code": "no_violation_tie_undefined",
                "message": (
                    "The stated tie priority lists four violation types but does not define how "
                    "a tied qualifying No Violation score competes with them."
                ),
            },
            {
                "code": "overlapping_risk_precedence_undefined",
                "message": (
                    "The policy defines conditions for CRITICAL, HIGH, and MEDIUM risk but does "
                    "not explicitly state which level wins when conditions from multiple levels "
                    "are simultaneously true."
                ),
            },
        ],
        "review_status": "generated",
    }


def _grounded_prompt(
    items: list[dict[str, Any]],
    source_item_ids: list[str],
    framing: str,
) -> str:
    """Build minimal execution framing around exact Policy excerpts."""

    by_id = {item["source_item_id"]: item["text"] for item in items}
    excerpts = "\n\n".join(by_id[item_id] for item_id in source_item_ids)
    return f"{framing}\n\nPolicy text (verbatim):\n\n{excerpts}"


def _integer_score(maximum: int) -> dict[str, Any]:
    return {"type": "integer", "minimum": 0, "maximum": maximum}


def _node_result_schema(
    category: str,
    *,
    state_properties: dict[str, Any] | None = None,
    required_state: list[str] | None = None,
    summary_pattern: str | None = None,
) -> dict[str, Any]:
    """Return a closed Draft 2020-12 schema for one complete NodeResult."""

    summary: dict[str, Any] = {"type": "string", "minLength": 1}
    if summary_pattern:
        summary["pattern"] = summary_pattern
    state_updates: dict[str, Any] = {
        "type": "object",
        "properties": state_properties or {},
        "additionalProperties": True,
    }
    if required_state:
        state_updates["required"] = required_state
    evidence_refs: dict[str, Any] = {
        "type": "array",
        "items": {"type": "string", "minLength": 1},
        "uniqueItems": True,
    }
    if category == "observe":
        evidence_refs["minItems"] = 1
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": ["summary", "evidence_refs", "reason_codes", "state_updates"],
        "properties": {
            "summary": summary,
            "evidence_refs": evidence_refs,
            "reason_codes": {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "uniqueItems": True,
            },
            "state_updates": state_updates,
        },
    }


def _segment(
    segment_id: str,
    title: str,
    start: str,
    end: str,
    text: str,
) -> dict[str, Any]:
    return {
        "segment_id": segment_id,
        "title": title,
        "locator": {"start": start, "end": end},
        "text": text,
    }


def _item(
    source_item_id: str,
    segment_id: str,
    text: str,
    disposition: str,
    consuming_node_ids: list[str] | None = None,
) -> dict[str, Any]:
    item: dict[str, Any] = {
        "source_item_id": source_item_id,
        "segment_id": segment_id,
        "text": text,
        "disposition": disposition,
    }
    if consuming_node_ids:
        item["consuming_node_ids"] = consuming_node_ids
    return item


def _node(
    node_id: str,
    segment_id: str,
    source_item_ids: list[str],
    title: str,
    category: str,
    prompt: str,
    result_requirement: str,
    output_schema: dict[str, Any],
    next_nodes: list[str],
) -> dict[str, Any]:
    return {
        "node_id": node_id,
        "segment_id": segment_id,
        "source_item_ids": source_item_ids,
        "title": title,
        "category": category,
        "prompt": prompt,
        "result_requirement": result_requirement,
        "output_schema": output_schema,
        "policy_refs": [
            {
                "source_id": "referral_abuse_policy",
                "segment_id": segment_id,
            }
        ],
        "knowledge_refs": [],
        "skills": [],
        "control": CONTROL,
        "next": next_nodes,
    }


def _between(text: str, start: str, end: str) -> str:
    start_index = text.index(start)
    end_index = text.index(end, start_index)
    return text[start_index:end_index].rstrip()


if __name__ == "__main__":
    main()
