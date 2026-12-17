"""Step 1 of the node-construction flow (G -> U): condition-expression helpers plus Flow / Graph / build_graph.

Pure and deterministic: ruleset files + unit fields (step 2.1) -> units, edges, chains, groups and the structure errors.
A unit is a plain dict (JSON-able). `fields` is {"rules": {rule_id: {...}}, "conds": {decide_id: {...}}}: the step 2.1 unit fields.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

INF = math.inf
OP_TEXT = {"equal": "=", "less_than": "<", "greater_than": ">"}


class FieldsError(ValueError):
    """The unit fields do not cover the units of the ruleset."""


def js_truthy(value: Any) -> bool:
    """Truthiness as in JavaScript: an empty object or list is truthy."""
    if isinstance(value, (dict, list)):
        return True
    return bool(value)


def js_str(value: Any) -> str:
    """String conversion as in JavaScript template text (true / null / 3 for 3.0)."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (dict, list)):
        return "[object Object]" if isinstance(value, dict) else ",".join(js_str(v) for v in value)
    return str(value)


# ---------- condition expressions (relations.json via_condition / atomic-rules.json condition) ----------


def leaves_of(expr: Any) -> list[str]:
    if isinstance(expr, str):
        return [expr] if expr else []
    if not isinstance(expr, dict):
        return []
    if "not" in expr:
        return leaves_of(expr["not"])
    children = expr["any"] if js_truthy(expr.get("any")) else expr.get("all") if js_truthy(expr.get("all")) else []
    return [leaf for child in children for leaf in leaves_of(child)] if isinstance(children, list) else []


def via_key(expr: Any) -> str:
    return "+".join(dict.fromkeys(leaves_of(expr)))


def _cond_text(condition: dict[str, Any]) -> str:
    operator = condition.get("operator")
    return f"{js_str(condition.get('subject'))} {js_str(OP_TEXT.get(operator, operator))} {js_str(condition.get('value'))}"


def via_tree(expr: Any, cm: dict[str, Any]) -> dict[str, Any]:
    if isinstance(expr, str):
        if expr in cm:
            return {"type": "leaf", "id": expr, "text": _cond_text(cm[expr]), "broken": False}
        return {"type": "leaf", "id": expr, "text": f"⚠ {expr} (unknown condition)", "broken": True}
    if isinstance(expr, dict):
        if "not" in expr:
            return {"type": "not", "children": [via_tree(expr["not"], cm)]}
        kind = "any" if isinstance(expr.get("any"), list) else "all" if isinstance(expr.get("all"), list) else None
        if kind:
            return {"type": kind, "children": [via_tree(child, cm) for child in expr[kind]]}
    return {"type": "leaf", "id": None, "text": "⚠ unsupported condition shape", "broken": True}


def tree_text(tree: dict[str, Any]) -> str:
    """A group is wrapped in parentheses only when it has more than one child."""
    if tree["type"] == "leaf":
        return tree["text"]
    if tree["type"] == "not":
        return f"NOT ({tree_text(tree['children'][0])})"
    joined = (" OR " if tree["type"] == "any" else " AND ").join(tree_text(child) for child in tree["children"])
    return f"({joined})" if len(tree["children"]) > 1 else joined


def via_text(expr: Any, cm: dict[str, Any]) -> str:
    return tree_text(via_tree(expr, cm))


def expr_tree(node: dict[str, Any], cm: dict[str, Any]) -> dict[str, Any]:
    """A step 2.1 expr (leaves carry subject / value) as the same tree shape as via_tree."""
    if node.get("condition_id"):
        condition = cm.get(node["condition_id"])
        operator = OP_TEXT.get(condition.get("operator"), condition.get("operator")) if condition else "?"
        return {
            "type": "leaf",
            "id": node["condition_id"],
            "text": f"{node['subject']['ref']} {operator} {node['value']['ref']}",
            "broken": condition is None,
        }
    return {"type": node["type"], "children": [expr_tree(child, cm) for child in node["children"]]}


# ---------- dataset -> flow data ----------


def _items(dataset: dict[str, Any], file_key: str, list_key: str) -> list[Any]:
    document = dataset.get(file_key)
    items = document.get(list_key) if isinstance(document, dict) else None
    return items if isinstance(items, list) else []


@dataclass
class Flow:
    rules: list[dict[str, Any]] = field(default_factory=list)
    conds: list[dict[str, Any]] = field(default_factory=list)
    edges: list[dict[str, Any]] = field(default_factory=list)
    info: dict[str, str] = field(default_factory=dict)
    rule_info: dict[str, list[str]] = field(default_factory=dict)


def _rule_line(rule: dict[str, Any]) -> int:
    match = re.match(r"R_L(\d+)_", str(rule.get("rule_id")))
    if match:
        return int(match.group(1))
    numbers = []
    for key in (rule.get("original_line") or {}) if isinstance(rule.get("original_line"), dict) else {}:
        try:
            number = float(key)
        except ValueError:
            continue
        if math.isfinite(number):
            numbers.append(number)
    return int(min(numbers)) if numbers else 0


def flow_data(dataset: dict[str, Any]) -> Flow:
    """The ruleset files as the flat structure step 1 works on.

    Information is attached to the rules it points to (context / defines relations); only sequential and conditional relations are edges.
    """

    rules = [r for r in _items(dataset, "rules", "rules") if isinstance(r, dict)]
    conditions = [c for c in _items(dataset, "conditions", "conditions") if isinstance(c, dict)]
    information = [i for i in _items(dataset, "information", "information") if isinstance(i, dict)]
    relations = [e for e in _items(dataset, "relations", "relations") if isinstance(e, dict)]
    flow = Flow()
    for rule in rules:
        action = rule.get("action") if isinstance(rule.get("action"), dict) else {}
        flow.rules.append(
            {
                "id": rule.get("rule_id"),
                "line": _rule_line(rule),
                "cond": rule.get("condition"),
                "branch": rule.get("branch"),
                "text": action.get("do") if action.get("do") is not None else "",
                "modality": action.get("modality"),
                "policy_line": " ".join(str(text) for text in rule["original_line"].values()) if isinstance(rule.get("original_line"), dict) else "",
            }
        )
    for condition in conditions:
        match = re.match(r"C_(\d+)_", str(condition.get("condition_id")))
        flow.conds.append(
            {
                "id": condition.get("condition_id"),
                "line": int(match.group(1)) if match else 0,
                "subject": condition.get("subject"),
                "operator": condition.get("operator"),
                "value": condition.get("value"),
            }
        )
    for item in information:
        flow.info[item.get("information_id")] = item.get("text")
    for relation in relations:
        kind = relation.get("type")
        if kind in ("sequential", "conditional"):
            flow.edges.append(
                {"type": kind, "from": relation.get("from"), "to": relation.get("to"), "via": relation.get("via_condition"), "branch": relation.get("branch")}
            )
        elif kind in ("context", "defines") and relation.get("from") in flow.info:
            linked = flow.rule_info.setdefault(relation.get("to"), [])
            if relation.get("from") not in linked:
                linked.append(relation.get("from"))
    return flow


# ---------- step 1 + structure checks of step 2.1 ----------


@dataclass
class Graph:
    units: dict[str, dict[str, Any]]
    edges: list[dict[str, Any]]
    succ: dict[str, list[dict[str, Any]]]
    pred: dict[str, list[dict[str, Any]]]
    chains: list[list[str]]
    groups: list[dict[str, Any]]
    globals: list[dict[str, Any]]
    errors: list[str]
    cm: dict[str, dict[str, Any]]
    rules: dict[str, dict[str, Any]]


def stub_fields(flow: Flow) -> dict[str, Any]:
    """Placeholder unit fields: enough to rebuild the structure of step 1 (ids, edges, chains) from the ruleset alone."""

    fields: dict[str, Any] = {"rules": {}, "conds": {}}
    for rule in flow.rules:
        fields["rules"][rule["id"]] = {"category": "observe", "tools": [], "memory_fields": [], "speak_to_user": False, "llm_required": False}
    for edge in flow.edges:
        if edge["type"] != "sequential":
            leaves = [{"condition_id": leaf, "subject": {"origin": "env", "ref": ""}, "value": {"origin": "env", "ref": ""}} for leaf in leaves_of(edge["via"])]
            fields["conds"][via_key(edge["via"])] = {"memory_fields": [], "llm_required": False, "expr": {"type": "all", "children": leaves}}
    return fields


def _field(fields: dict[str, Any], kind: str, unit_id: str) -> dict[str, Any]:
    record = (fields.get(kind) or {}).get(unit_id)
    if not isinstance(record, dict):
        raise FieldsError(f"No unit fields for {unit_id}")
    return record


def build_graph(flow: Flow, fields: dict[str, Any]) -> Graph:
    rules = {r["id"]: r for r in flow.rules}
    cm = {c["id"]: c for c in flow.conds}
    errors: list[str] = []
    touched: set[Any] = set()
    for edge in flow.edges:
        touched.add(edge["from"])
        touched.add(edge["to"])
    globals_ = [r for r in flow.rules if not js_truthy(r["cond"]) and r["id"] not in touched]
    global_ids = {r["id"] for r in globals_}

    units: dict[str, dict[str, Any]] = {}
    for rule in flow.rules:
        if rule["id"] in global_ids:
            continue
        f = _field(fields, "rules", rule["id"])
        units[rule["id"]] = {
            "id": rule["id"],
            "kind": "rule",
            "category": f["category"],
            "line": rule["line"],
            "text": rule["text"],
            "modality": rule["modality"],
            "tools": f["tools"],
            "memory_fields": f["memory_fields"],
            "tool_count": len(f["tools"]),
            "update_memory": len(f["memory_fields"]) > 0,
            "speak_to_user": f["speak_to_user"],
            "llm_required": f["llm_required"],
            "info": flow.rule_info.get(rule["id"], []),
            "inf": str(rule["id"]).endswith("_inf"),
        }

    d_edges: dict[str, list[dict[str, Any]]] = {}
    d_via: dict[str, Any] = {}
    edges: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add_edge(source: str, target: str, label: Any) -> None:
        key = f"{source}>{target}"
        if key not in seen:
            seen.add(key)
            edges.append({"from": source, "to": target, "label": label})

    for edge in flow.edges:
        if edge["type"] == "sequential":
            add_edge(edge["from"], edge["to"], None)
            continue
        decide_id = via_key(edge["via"])
        if decide_id in d_via and d_via[decide_id] != edge["via"]:
            errors.append(f"Decide id {decide_id} maps to several condition expressions with different structures")
        d_via.setdefault(decide_id, edge["via"])
        d_edges.setdefault(decide_id, []).append(edge)
        add_edge(edge["from"], decide_id, None)
        add_edge(decide_id, edge["to"], edge["branch"])

    for decide_id, routed in d_edges.items():
        f = _field(fields, "conds", decide_id)
        lines = [cm[leaf]["line"] if leaf in cm else INF for leaf in leaves_of(d_via[decide_id])]
        unit: dict[str, Any] = {
            "id": decide_id,
            "kind": "decide",
            "line": min(lines) if lines else INF,
            "cond": d_via[decide_id],
            "tools": [],
            "memory_fields": f["memory_fields"],
            "update_memory": len(f["memory_fields"]) > 0,
            "speak_to_user": False,
            "tool_count": 0,
            "info": [],
            "branches": [{"label": e["branch"], "to": e["to"]} for e in routed],
            "llm_required": f["llm_required"],
            "expr": f["expr"],
            "leaves": [],
        }
        units[decide_id] = unit

        def walk(node: dict[str, Any], leaves: list[dict[str, Any]] = unit["leaves"]) -> int:
            if node.get("type"):
                return 1 + max((walk(child) for child in node["children"]), default=0)
            leaves.append(node)
            return 0

        unit["nesting_depth"] = walk(unit["expr"])
        unit["operands"] = [
            op for leaf in unit["leaves"] for op in ({"role": "subject", **leaf["subject"]}, {"role": "value", **leaf["value"]})
        ]
        unit["condition_count"] = len(unit["leaves"])
        unit["memory_operand_count"] = sum(1 for o in unit["operands"] if o.get("origin") == "memory")
        unit["env_operand_count"] = sum(1 for o in unit["operands"] if o.get("origin") == "env")

    succ: dict[str, list[dict[str, Any]]] = {uid: [] for uid in units}
    pred: dict[str, list[dict[str, Any]]] = {uid: [] for uid in units}
    for edge in edges:
        succ[edge["from"]].append(edge)
        pred[edge["to"]].append(edge)
    for unit in units.values():
        if unit["kind"] != "decide" and len(succ[unit["id"]]) > 1:
            errors.append(f"{unit['id']} has several successors")
        if len(pred[unit["id"]]) > 1:
            errors.append(f"{unit['id']} has several predecessors")

    # step 2.1 validation of the Decide operands (needs the edges, so it runs here)
    def ancestors(unit_id: str) -> list[str]:
        found: dict[str, None] = {}
        stack = [unit_id]
        while stack:
            for edge in pred[stack.pop()]:
                if edge["from"] not in found:
                    found[edge["from"]] = None
                    stack.append(edge["from"])
        return list(found)

    def check_tree(node: dict[str, Any], unit_id: str) -> None:
        if node.get("type"):
            if node["type"] not in ("any", "all", "not"):
                errors.append(f"{unit_id}: expr has an invalid type {node['type']}")
            if node["type"] == "not" and len(node["children"]) != 1:
                errors.append(f"{unit_id}: not must have exactly one child")
            for child in node["children"]:
                check_tree(child, unit_id)

    for unit in [u for u in units.values() if u["kind"] == "decide"]:
        anc = ancestors(unit["id"])
        check_tree(unit["expr"], unit["id"])
        for operand in unit["operands"]:
            operand["src"] = None
            if operand["role"] == "subject" and operand.get("origin") == "constant":
                errors.append(f"{unit['id']}: the subject cannot be a constant: {operand.get('ref')}")
            if operand.get("origin") == "memory":
                producer = next((units[i] for i in anc if any(m["name"] == operand.get("ref") for m in units[i]["memory_fields"])), None)
                if producer is None:
                    errors.append(f"{unit['id']}: memory operand {operand.get('ref')} has no matching memory_fields in any ancestor unit")
                    continue
                item = next(m for m in producer["memory_fields"] if m["name"] == operand.get("ref"))
                if unit["id"] not in item["consumers"]:
                    errors.append(f"{producer['id']}: consumers of memory_fields {operand.get('ref')} do not include {unit['id']}")
                else:
                    operand["src"] = producer["id"]
        unit["mem_srcs"] = [o["src"] for o in unit["operands"] if o["src"]]
        unit["memory_sources"] = list(dict.fromkeys(unit["mem_srcs"]))
    for unit in units.values():
        for item in unit["memory_fields"]:
            for consumer in item["consumers"]:
                decide = units.get(consumer)
                if decide and decide["kind"] == "decide" and not any(o.get("origin") == "memory" and o.get("ref") == item["name"] for o in decide["operands"]):
                    errors.append(f"{unit['id']}: memory_fields {item['name']} lists {consumer} but it has no matching memory operand")

    # maximal chains
    heads = [u for u in units.values() if not (len(pred[u["id"]]) == 1 and len(succ[pred[u["id"]][0]["from"]]) == 1)]
    chains = []
    for head in heads:
        chain = [head["id"]]
        current = head["id"]
        while len(succ[current]) == 1 and len(pred[succ[current][0]["to"]]) == 1:
            current = succ[current][0]["to"]
            chain.append(current)
        chains.append(chain)
    chains.sort(key=lambda c: (units[c[0]]["line"], c[0]))

    # groups = weakly connected components
    parent = {uid: uid for uid in units}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for edge in edges:
        parent[find(edge["from"])] = find(edge["to"])
    members: dict[str, list[str]] = {}
    for uid in units:
        members.setdefault(find(uid), []).append(uid)
    groups = sorted(({"ids": ids, "line": min(units[i]["line"] for i in ids)} for ids in members.values()), key=lambda g: g["line"])
    for unit in units.values():
        if unit["kind"] == "decide":
            unit["nbranch"] = len(unit["branches"])
    return Graph(units, edges, succ, pred, chains, groups, globals_, errors, cm, rules)
