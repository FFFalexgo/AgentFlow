"""Conservative structural preflight for AgentFlow dispute policy fixtures."""

import argparse
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CASES = ROOT / "fixtures" / "dispute_policy_cases"
DEFAULT_POLICY = ROOT / "graph" / "cce0001" / "package" / "policy.md"
DEFAULT_GRAPH = ROOT / "graph" / "cce0001" / "package" / "graph.json"


def _finding(level: str, gate: str, evidence: str, repair: str = "", decision: str | None = None, missing_fact: str | None = None) -> dict[str, str]:
    finding = {"level": level, "gate": gate, "evidence": evidence}
    if repair:
        finding["suggested_repair"] = repair
    if decision:
        finding["decision"] = decision
    if missing_fact:
        finding["missing_fact"] = missing_fact
    return finding


def _tool_names(value: list[list[str]]) -> set[str]:
    return {_event_tool(item) for stage in value for item in stage}


def _event_tool(event: str) -> str:
    return "end_with_execute_policy_action" if event.startswith("policy_action:") else event


def _has_support(case: dict[str, Any], phrases: tuple[str, ...]) -> bool:
    simulation = case["simulation"]
    text = " ".join([simulation["initial_message"], *simulation["customer_facts"]]).lower()
    return all(phrase in text for phrase in phrases)


def _audit_case(case: dict[str, Any], policy_text: str) -> dict[str, Any]:
    expected = case["expected"]
    findings: list[dict[str, str]] = []
    required = set(expected["required_tool_calls"])
    chain = _tool_names(expected["business_tool_chain"])
    decisions = expected["policy_decisions"]
    if not case["simulation"]["initial_message"].strip() or not case["simulation"]["customer_facts"]:
        findings.append(_finding("FAIL", "customer_observability", "simulation initial message or customer facts is empty.", "Add the initial request and customer-answerable facts."))
    for decision, phrases in {"transaction_recognition": ("confirm",), "fraud_classification": ("authorized",), "form_delivery": ("delivery",)}.items():
        if decision in decisions and not _has_support(case, phrases):
            findings.append(_finding("WARN", "customer_observability", f"No simple evidence phrase for customer decision {decision!r} in simulation facts.", "Manually confirm the simulator can answer without backend knowledge.", decision))
    for decision, tool in {"merchant_credit": "check_merchant_credits", "reason_code": "lookup_chargeback_rule", "timeframe": "calculate_dispute_timeframe", "form_requirement": "lookup_dispute_form_requirement"}.items():
        if decision in decisions and tool not in required:
            findings.append(_finding("FAIL", "backend_observability", f"Decision {decision!r} is present but {tool!r} is not required.", f"Require {tool} before the {decision} decision.", decision, tool))
    if missing_chain := chain - required:
        findings.append(_finding("FAIL", "tool_contract", f"Business-chain tools omitted from required_tool_calls: {sorted(missing_chain)}.", "Add each chain tool to required_tool_calls."))
    if overlap := required.intersection(expected["forbidden_tool_calls"]):
        findings.append(_finding("FAIL", "scoring_contract", f"Tools are both required and forbidden: {sorted(overlap)}.", "Make positive and negative scoring contracts disjoint."))
    for before, after in expected["business_tool_dependencies"]:
        if _event_tool(before) not in required or _event_tool(after) not in required:
            findings.append(_finding("FAIL", "tool_contract", f"Dependency {before!r} -> {after!r} references a non-required tool.", "Align dependencies with required_tool_calls."))
    rule = case.get("mock_reference_data", {}).get("chargeback_rule", {})
    form_rule = case.get("mock_reference_data", {}).get("form_rule", {})
    reason_code = rule.get("reason_code")
    if reason_code and reason_code != form_rule.get("reason_code"):
        findings.append(_finding("FAIL", "vocabulary", "chargeback_rule.reason_code does not equal form_rule.reason_code.", "Return one canonical reason code through both tools.", "form_requirement", "canonical reason-code mapping"))
    if isinstance(reason_code, str) and reason_code.startswith("SYN-") and reason_code not in policy_text:
        findings.append(_finding("FAIL", "vocabulary", f"Backend exposes {reason_code!r}, absent from the policy text used for eForm routing.", "Replace it with a policy-defined reason code, or add an explicit policy-supported mapping before form selection.", "form_requirement", "policy-compatible reason code"))
    document_type = form_rule.get("document_type")
    golden_document_type = expected.get("form_document_type")
    if form_rule.get("form_required") and not document_type:
        findings.append(_finding("FAIL", "backend_observability", "A required form has no backend document_type.", "Return the exact document type from lookup_dispute_form_requirement.", "form_document_type", "backend document type"))
    if golden_document_type != document_type:
        findings.append(_finding("FAIL", "scoring_contract", "expected.form_document_type does not match form_rule.document_type.", "Copy the backend document type into the Golden contract.", "form_document_type"))
    outcome = expected["terminal_outcome"]
    mutation_tools = {"complete_smart_dispute_writeoff", "create_dispute_claim", "memo_dispute_account", "complete_mandatory_disclosure", "block_fraud_card", "prepare_and_send_dispute_form"}
    if not (required.intersection(mutation_tools) or outcome in case.get("policy_actions", {})):
        findings.append(_finding("FAIL", "terminal_side_effect", f"Terminal outcome {outcome!r} has no required mutating tool or configured policy action.", "Add a successful observable terminal action and score its event."))
    for tool, prerequisite in {"lookup_chargeback_rule": "search_transactions", "check_dispute_eligibility": "search_transactions", "calculate_dispute_timeframe": "lookup_chargeback_rule", "create_dispute_claim": "check_dispute_eligibility", "lookup_dispute_form_requirement": "create_dispute_claim", "prepare_and_send_dispute_form": "select_form_delivery_method_with_user_confirmed_method", "memo_dispute_account": "complete_mandatory_disclosure"}.items():
        if tool in required and prerequisite not in required:
            findings.append(_finding("FAIL", "tool_prerequisites", f"{tool!r} requires {prerequisite!r}, but the prerequisite is absent from required_tool_calls.", f"Require {prerequisite} before {tool}."))
    if not findings:
        findings.append(_finding("PASS", "structural_preflight", "Fixture contract, tool dependencies, and exposed reference values are structurally consistent."))
    levels = {item["level"] for item in findings}
    status = "FAIL" if "FAIL" in levels else "WARN" if "WARN" in levels else "PASS"
    return {"case_id": case["case_id"], "status": status, "evidence": {"fixture": case["case_id"], "source": case.get("source"), "terminal_outcome": outcome}, "findings": findings, "missing_facts": [item["missing_fact"] for item in findings if "missing_fact" in item], "non_unique_decisions": [item["decision"] for item in findings if item.get("gate") in {"customer_observability", "backend_observability", "vocabulary"} and "decision" in item]}


def _audit_graph(graph: dict[str, Any], policy_text: str) -> dict[str, Any]:
    """Find fidelity failures and likely straight-through guidance nodes."""
    findings: list[dict[str, str]] = []
    nodes = graph["nodes"]
    incoming: dict[str, list[tuple[str, str | None]]] = {
        node_id: [] for node_id in nodes
    }
    for source, node in nodes.items():
        if node["category"] == "decide":
            for outcome, branch in node["branches"].items():
                for target in branch["next"]:
                    incoming[target].append((source, outcome))
        else:
            for target in node["next"]:
                incoming[target].append((source, None))

    marker = "Policy text (apply verbatim):\n"
    for node_id, node in nodes.items():
        prompt = node["prompt"]
        if marker not in prompt:
            findings.append(_finding("FAIL", "policy_fidelity", f"Node {node_id!r} does not separate graph scaffolding from verbatim policy text.", "Add a short graph instruction followed by a verbatim policy excerpt."))
            continue
        _, quoted = prompt.split(marker, 1)
        missing = [line.strip() for line in quoted.splitlines() if line.strip() and line.strip() not in policy_text]
        if missing:
            findings.append(_finding("FAIL", "policy_fidelity", f"Node {node_id!r} has quoted text absent from policy: {missing[0]!r}.", "Replace paraphrased policy content with a scoped verbatim excerpt."))
        if node["category"] != "process" or len(node["next"]) != 1 or "### Step " in prompt:
            continue
        selected_action = any(outcome == node_id for _, outcome in incoming[node_id])
        if not selected_action:
            findings.append(_finding("WARN", "node_granularity", f"Process node {node_id!r} has one successor, is not a numbered policy step, and is not selected by a same-named decision branch.", "Merge it into the owning numbered step or decision gateway unless it independently changes action or terminal behavior."))
    if not findings:
        findings.append(_finding("PASS", "graph_preflight", "Policy fidelity and graph-wide node granularity checks passed."))
    levels = {item["level"] for item in findings}
    status = "FAIL" if "FAIL" in levels else "WARN" if "WARN" in levels else "PASS"
    return {"status": status, "findings": findings}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--case", dest="case_id")
    parser.add_argument("--policy", type=Path, default=DEFAULT_POLICY)
    parser.add_argument("--graph", type=Path, default=DEFAULT_GRAPH)
    parser.add_argument("--json", type=Path, dest="json_path")
    args = parser.parse_args()
    policy_text = args.policy.read_text(encoding="utf-8")
    graph_report = _audit_graph(
        json.loads(args.graph.read_text(encoding="utf-8")), policy_text
    )
    reports = []
    for path in sorted(args.cases.glob("*.json")):
        case = json.loads(path.read_text(encoding="utf-8"))
        if not args.case_id or case["case_id"] == args.case_id:
            reports.append(_audit_case(case, policy_text))
    if args.case_id and not reports:
        raise SystemExit(f"No fixture has case_id {args.case_id!r}.")
    summary = {status: sum(item["status"] == status for item in reports) for status in ("PASS", "WARN", "FAIL")}
    rendered = json.dumps({"summary": summary, "graph": graph_report, "cases": reports}, indent=2) + "\n"
    if args.json_path:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(rendered, encoding="utf-8")
    print(rendered, end="")
    return 1 if summary["FAIL"] or graph_report["status"] == "FAIL" else 0


if __name__ == "__main__":
    raise SystemExit(main())
