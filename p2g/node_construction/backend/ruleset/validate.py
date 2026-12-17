"""Blocking validation of a loaded ruleset, plus the gate every server entry point runs before computing.

Errors are defects that make steps 1-5 crash or silently compute a wrong unit graph; warnings never block.
Findings are {level, code, text, ids}; the codes and texts are the same as the instant check the page runs in stage 0 (frontend/core/validate.js).
"""

from __future__ import annotations

import json
from typing import Any

from construction.graph_builder import js_str, js_truthy, leaves_of

RELATION_TYPES = ["sequential", "conditional", "context", "defines"]
_MISSING = object()


class ValidationFailed(ValueError):
    def __init__(self, findings: list[dict[str, Any]]) -> None:
        super().__init__("The ruleset has validation errors.")
        self.findings = findings


def _check_expr(expr: Any, condition_ids: set[str], problems: list[str]) -> None:
    """A condition expression is a condition_id string or {any: [..]} / {all: [..]} / {not: x}."""
    if isinstance(expr, str):
        if expr not in condition_ids:
            problems.append(f'unknown condition "{expr}"')
        return
    if isinstance(expr, dict):
        if "not" in expr:
            _check_expr(expr["not"], condition_ids, problems)
            return
        group = expr["any"] if isinstance(expr.get("any"), list) else expr["all"] if isinstance(expr.get("all"), list) else None
        if group is not None:
            if not group:
                problems.append("empty any/all group")
            for sub in group:
                _check_expr(sub, condition_ids, problems)
            return
    problems.append("unsupported condition shape")


def validate_dataset(dataset: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []

    def add(level: str, code: str, text: str, ids: list[Any] | None = None) -> None:
        out.append({"level": level, "code": code, "text": text, "ids": [i for i in (ids or []) if isinstance(i, str)]})

    def as_list(file: str, key: str) -> list[Any] | None:
        document = dataset.get(file) if isinstance(dataset, dict) else None
        value = document.get(key, _MISSING) if isinstance(document, dict) else _MISSING
        if isinstance(value, list):
            return value
        return [] if value is _MISSING else None

    rules = as_list("rules", "rules")
    conditions = as_list("conditions", "conditions")
    information = as_list("information", "information")
    relations = as_list("relations", "relations")
    issues = as_list("issues", "issues")
    if rules is None:
        add("error", "rules-not-list", 'atomic-rules.json: "rules" is not a list.')
    if conditions is None:
        add("error", "conditions-not-list", 'conditions.json: "conditions" is not a list.')
    if information is None:
        add("error", "information-not-list", 'information.json: "information" is not a list.')
    if relations is None:
        add("error", "relations-not-list", 'relations.json: "relations" is not a list.')
    if rules is None or conditions is None or information is None or relations is None:
        return out
    if not rules:
        add("error", "rules-empty", "atomic-rules.json has no rules, there is nothing to compute.")

    def check_ids(items: list[Any], key: str, label: str) -> set[str]:
        seen: dict[str, None] = {}
        for i, item in enumerate(items):
            item_id = item.get(key) if isinstance(item, dict) else None
            if not isinstance(item_id, str) or not item_id:
                add("error", f"{label}-no-id", f"{label} #{i + 1} has no {key}.")
                continue
            if item_id in seen:
                add("error", f"{label}-duplicate", f'Duplicate {label} id "{item_id}".', [item_id])
            seen[item_id] = None
        return set(seen)

    # insertion order matters for the cycle search below, so the rule ids are kept as an ordered dict
    rule_ids = dict.fromkeys(r["rule_id"] for r in rules if isinstance(r, dict) and isinstance(r.get("rule_id"), str) and r["rule_id"])
    check_ids(rules, "rule_id", "rule")
    condition_ids = check_ids(conditions, "condition_id", "condition")
    info_ids = check_ids(information, "information_id", "information")
    for item_id in info_ids:
        if item_id in rule_ids:
            add("error", "id-collision", f'Id "{item_id}" is used by both a rule and an information item.', [item_id])

    for rule in rules:
        if not isinstance(rule, dict) or not isinstance(rule.get("rule_id"), str):
            continue
        if js_truthy(rule.get("condition")):
            problems: list[str] = []
            _check_expr(rule["condition"], condition_ids, problems)
            for problem in dict.fromkeys(problems):
                add("error", "rule-condition", f"Rule {rule['rule_id']}: {problem}.", [rule["rule_id"]])
        action = rule.get("action")
        if not (action.get("modality") if isinstance(action, dict) else None):
            add("warn", "rule-no-modality", f'Rule {rule["rule_id"]} has no action.modality (shown as "rule").', [rule["rule_id"]])

    flow: list[dict[str, Any]] = []  # valid rule -> rule relations
    for i, rel in enumerate(relations):
        if not isinstance(rel, dict):
            add("error", "relation-malformed", f"Relation #{i + 1} is not an object.")
            continue
        rid = rel["relation_id"] if isinstance(rel.get("relation_id"), str) else f"#{i + 1}"
        kind = rel.get("type")
        if kind not in RELATION_TYPES:
            shown = f' "{js_str(kind)}"' if js_truthy(kind) else ""
            add("error", "relation-type", f"Relation {rid} has {'unknown' if js_truthy(kind) else 'no'} type{shown}.", [rel.get("relation_id")])
            continue
        if not isinstance(rel.get("from"), str) or not isinstance(rel.get("to"), str):
            add("error", "relation-incomplete", f"Relation {rid} is missing from / to.", [rel.get("relation_id")])
            continue
        if kind in ("context", "defines"):
            if rel["from"] not in info_ids:
                add("warn", "info-link-source", f'Relation {rid}: "{rel["from"]}" is not an information item; the link is ignored by the computation.', [rel.get("relation_id"), rel["from"]])
            elif rel["to"] not in rule_ids:
                add("warn", "info-link-target", f'Relation {rid}: information link points at unknown rule "{rel["to"]}".', [rel.get("relation_id"), rel["to"]])
            continue
        ok = True
        for end in (rel["from"], rel["to"]):
            if end not in rule_ids:
                add("error", "relation-endpoint", f'Relation {rid} references unknown rule "{end}".', [rel.get("relation_id"), end])
                ok = False
        if kind == "conditional":
            if not js_truthy(rel.get("via_condition")):
                add("error", "relation-no-condition", f"Conditional relation {rid} has no via_condition.", [rel.get("relation_id")])
                ok = False
            else:
                problems = []
                _check_expr(rel["via_condition"], condition_ids, problems)
                for problem in dict.fromkeys(problems):
                    add("error", "relation-condition", f"Relation {rid}: {problem}.", [rel.get("relation_id")])
                if problems:
                    ok = False
        if ok:
            flow.append(rel)

    # rule-flow cycles: iterative DFS over the valid relations (a self loop is a cycle too)
    outgoing: dict[str, list[dict[str, Any]]] = {rid: [] for rid in rule_ids}
    for rel in flow:
        outgoing[rel["from"]].append(rel)
    state: dict[str, int] = {}  # 1 = on the DFS path, 2 = done
    for start in rule_ids:
        if start in state:
            continue
        stack = [[start, 0]]
        state[start] = 1
        while stack:
            top = stack[-1]
            edges = outgoing[top[0]]
            if top[1] >= len(edges):
                state[top[0]] = 2
                stack.pop()
                continue
            rel = edges[top[1]]
            top[1] += 1
            seen = state.get(rel["to"])
            if seen == 1:
                add("error", "cycle", f"Relation {rel.get('relation_id')} ({rel['from']} -> {rel['to']}) closes a cycle in the rule flow.", [rel.get("relation_id")])
            elif not seen:
                state[rel["to"]] = 1
                stack.append([rel["to"], 0])

    # unit-level structure as step 1 builds it: a conditional relation goes through a Decide unit keyed by its condition leaves
    succ: dict[str, list[Any]] = {}
    pred: dict[str, list[Any]] = {}
    seen_edges: set[str] = set()
    decide_via: dict[str, dict[str, Any]] = {}

    def link(source: str, target: str, relation_id: Any) -> None:
        key = f"{source}>{target}"
        if key in seen_edges:
            return
        seen_edges.add(key)
        succ.setdefault(source, []).append(relation_id)
        pred.setdefault(target, []).append(relation_id)

    for rel in flow:
        if rel["type"] == "sequential":
            link(rel["from"], rel["to"], rel.get("relation_id"))
            continue
        key = "+".join(dict.fromkeys(leaves_of(rel["via_condition"])))
        decide = "decide:" + key
        text = json.dumps(rel["via_condition"], separators=(",", ":"), ensure_ascii=False)
        if decide in decide_via and decide_via[decide]["text"] != text:
            add(
                "error",
                "decide-conflict",
                f'Relation {rel.get("relation_id")}: the same conditions "{key}" are combined in a different structure by another relation.',
                [rel.get("relation_id"), decide_via[decide]["id"]],
            )
        else:
            decide_via[decide] = {"text": text, "id": rel.get("relation_id")}
        link(rel["from"], decide, rel.get("relation_id"))
        link(decide, rel["to"], rel.get("relation_id"))

    def label(unit_id: str) -> str:
        return "condition " + unit_id[7:] if unit_id.startswith("decide:") else unit_id

    for unit_id, rels in succ.items():
        if not unit_id.startswith("decide:") and len(rels) > 1:
            add("error", "fan-out", f"{label(unit_id)} has {len(rels)} successors; a rule may only continue to one (use a conditional relation to branch).", [unit_id, *rels])
    for unit_id, rels in pred.items():
        if len(rels) > 1:
            add("error", "fan-in", f"{label(unit_id)} has {len(rels)} predecessors; only one is supported.", [None if unit_id.startswith("decide:") else unit_id, *rels])

    relation_ids = [r.get("relation_id") for r in relations if isinstance(r, dict)]
    for issue in issues or []:
        item_ids = issue.get("item_ids") if isinstance(issue, dict) else None
        for item_id in item_ids if isinstance(item_ids, list) else []:
            if item_id not in rule_ids and item_id not in info_ids and item_id not in condition_ids and item_id not in relation_ids:
                add("warn", "issue-item", f'Issue {issue.get("issue_id")} references unknown id "{item_id}".', [issue.get("issue_id")])
    return out


def check_dataset(dataset: Any) -> list[dict[str, Any]]:
    """Validation errors and warnings; raises ValidationFailed when there is at least one error."""

    if not isinstance(dataset, dict):
        raise ValidationFailed([{"level": "error", "code": "dataset", "text": "The request has no dataset.", "ids": []}])
    findings = validate_dataset(dataset)
    if any(f["level"] == "error" for f in findings):
        raise ValidationFailed(findings)
    return findings
