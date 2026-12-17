"""Step 2.1 of the node-construction flow: fill in the unit fields with an LLM.

Step 1 (rule graph -> unit graph) is deterministic and lives in construction/graph_builder.py; here it only tells the model which units
exist, how they are connected and which Decide each conditional relation became. The LLM then extracts what the ruleset does not state:
category, tools, speak_to_user, llm_required, memory_fields and the operands of every Decide leaf. The result is the unit fields,
{"rules": {rule_id: {...}}, "conds": {decide_id: {...}}}, which construction/run.py turns into unit_graph.json and node.json.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Callable

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from construction.graph_builder import FieldsError, Flow, Graph, build_graph, flow_data, leaves_of, stub_fields
from construction.unit_graph_file import MEMORY_TYPES, ORIGINS, SCOPE_KINDS


class FeatureError(ValueError):
    """The ruleset or the model output cannot be used."""


# ---------- the deterministic structure the prompt is built from ----------

PROMPT_VERSION = "2"
SYSTEM_PROMPT = """You extract unit fields for a policy-to-node pipeline. Answer with one JSON object only, no prose.

The input is one connected flow of units. A unit is either a Rule unit (R_...) or a Decide unit (D:...), which checks one condition expression and branches. Units are listed in flow order; "next" lists the successors.

For every Rule unit give:
- category: "observe" if the rule acquires facts or evidence (reads a document, system or tool, or asks the user for input); "process" if it transforms, calculates, changes external state through a tool, tells the user a result, or records a pass/fail finding. A rule that both reads and transforms is "process".
- tools: names of the tools the rule calls (snake_case as written in the rule text; empty list if none).
- speak_to_user: true if the rule sends a message to the user.
- llm_required: true only if the unit must understand natural language, judge free text, phrase a message or reason about tool arguments. False for a comparison, reading a field from memory, a tool call whose arguments come straight from memory or constants, or a fixed message.
- memory_fields: runtime values this unit produces that LATER units need. Keep an item only if it is a discrete named value, is read by another unit, is not a case input, path or document handle, and downstream would execute wrongly without it. Each item: name (snake_case), type (dict|list|str|int|float|bool), definition, scope (the entity it belongs to, e.g. bill, line, customer), scope_kind (Execution|Document|Subject), consumers (ids of the units that read it; they must come later in the flow). Drop items with no consumers.

For every Decide unit give:
- llm_required, memory_fields (usually empty) as above.
- leaves: for each leaf condition id, the operands of its comparison: subject {origin, ref} and value {origin, ref}. origin is "memory" (ref = the name of a memory_fields item produced by an earlier unit), "env" (ref = short description of an environment value such as "current date") or "constant" (ref = the literal). The subject is never a constant.
- Whenever a leaf reads a memory value, that value must exist as a memory_fields item of an earlier Rule unit whose consumers include this Decide unit's id.

Output shape:
{"rules": {"R_...": {"category": "...", "tools": [], "speak_to_user": false, "llm_required": true, "memory_fields": []}},
 "conds": {"<decide id>": {"llm_required": false, "memory_fields": [], "leaves": {"C_...": {"subject": {"origin": "memory", "ref": "..."}, "value": {"origin": "constant", "ref": "..."}}}}}}"""


@dataclass
class Structure:
    """Deterministic step 1 as the extraction needs it: the units, how they connect and what the prompt shows about them."""

    flow: Flow
    graph: Graph

    @classmethod
    def from_dataset(cls, dataset: dict[str, Any]) -> Structure:
        try:
            flow = flow_data(dataset)
            return cls(flow, build_graph(flow, stub_fields(flow)))
        except (KeyError, TypeError, ValueError, AttributeError, FieldsError) as error:
            raise FeatureError(f"The ruleset cannot be turned into a unit graph ({type(error).__name__}: {error}).") from error

    def groups(self) -> list[list[str]]:
        return [sorted(g["ids"], key=lambda u: (self.graph.units[u]["line"], u)) for g in self.graph.groups]

    def successors(self, unit: str) -> list[str]:
        return [e["to"] for e in self.graph.succ[unit]]

    def ancestors(self, unit: str) -> set[str]:
        seen: set[str] = set()
        stack = [unit]
        while stack:
            for edge in self.graph.pred.get(stack.pop(), []):
                if edge["from"] not in seen:
                    seen.add(edge["from"])
                    stack.append(edge["from"])
        return seen

    def topological(self, group: list[str]) -> list[str]:
        units = self.graph.units
        key = lambda u: (units[u]["line"], u)  # noqa: E731
        indeg = {u: len([e for e in self.graph.pred[u] if e["from"] in group]) for u in group}
        ready = sorted([u for u in group if not indeg[u]], key=key)
        order: list[str] = []
        while ready:
            unit = ready.pop(0)
            order.append(unit)
            for nxt in self.successors(unit):
                indeg[nxt] -= 1
                if not indeg[nxt]:
                    ready.append(nxt)
            ready.sort(key=key)
        return order + [u for u in group if u not in order]

    def condition_text(self, condition_id: str) -> str:
        c = self.graph.cm.get(condition_id)
        return f"{c['subject']} {c['operator']} {c['value']}" if c else f"{condition_id} (unknown condition)"

    def describe_group(self, group: list[str]) -> str:
        lines = []
        for unit_id in self.topological(group):
            unit = self.graph.units[unit_id]
            nxt = ", ".join(self.successors(unit_id)) or "-"
            if unit["kind"] == "rule":
                lines.append(f"- {unit_id} [Rule] {unit['modality'] or ''}: {unit['text']}")
                lines.append(f"    policy line: {self.graph.rules[unit_id]['policy_line']}")
                for info_id in unit["info"]:
                    lines.append(f"    info: {self.flow.info[info_id]}")
                lines.append(f"    next: {nxt}")
            else:
                lines.append(f"- {unit_id} [Decide]")
                for leaf in dict.fromkeys(leaves_of(unit["cond"])):
                    lines.append(f"    leaf {leaf}: {self.condition_text(leaf)}")
                lines.append(f"    structure: {json.dumps(unit['cond'])}")
                lines.append("    branches: " + ", ".join(f"{b['label']} -> {b['to']}" for b in unit["branches"]))
        return "\n".join(lines)


# ---------- parsing and assembling the model's answer into unit fields ----------


def _parse_json_object(text: str) -> dict[str, Any]:
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise FeatureError("The model answer contains no JSON object.")
    try:
        value = json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise FeatureError(f"The model answer is not valid JSON: {error}") from error
    if not isinstance(value, dict):
        raise FeatureError("The model answer must be a JSON object.")
    return value


def _text_of(message: Any) -> str:
    content = getattr(message, "content", message)
    if isinstance(content, list):
        return "".join(part.get("text", "") if isinstance(part, dict) else str(part) for part in content)
    return str(content)


def _expr_skeleton(expr: Any) -> dict[str, Any]:
    """The via_condition expression as the tree of step 2.1's `expr` (leaves still without operands)."""

    if isinstance(expr, str):
        return {"condition_id": expr}
    if isinstance(expr, dict):
        if "not" in expr:
            return {"type": "not", "children": [_expr_skeleton(expr["not"])]}
        for op in ("any", "all"):
            if isinstance(expr.get(op), list):
                return {"type": op, "children": [_expr_skeleton(child) for child in expr[op]]}
    raise FeatureError(f"Unsupported condition shape: {json.dumps(expr)[:80]}")


def _expr_leaves(node: dict[str, Any]) -> list[dict[str, Any]]:
    if "type" in node:
        return [leaf for child in node["children"] for leaf in _expr_leaves(child)]
    return [node]


def _default_rule_features() -> dict[str, Any]:
    return {"category": "process", "tools": [], "memory_fields": [], "speak_to_user": False, "llm_required": True}


def _clean_memory_fields(raw: Any) -> list[dict[str, Any]]:
    fields = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        fields.append(
            {
                "name": str(item["name"]),
                "type": item.get("type") if item.get("type") in MEMORY_TYPES else "str",
                "definition": str(item.get("definition", "")),
                "scope": str(item.get("scope", "")),
                "scope_kind": item.get("scope_kind") if item.get("scope_kind") in SCOPE_KINDS else "Execution",
                "consumers": [str(c) for c in item.get("consumers", []) if isinstance(c, str)],
            }
        )
    return fields


def _operand(raw: Any, default_origin: str) -> dict[str, str]:
    raw = raw if isinstance(raw, dict) else {}
    origin = raw.get("origin") if raw.get("origin") in ORIGINS else default_origin
    return {"origin": origin, "ref": str(raw.get("ref", ""))}


def _assemble(plan: Structure, answers: list[dict[str, Any]]) -> dict[str, Any]:
    """Merge the model answers into the unit fields, filling gaps with defaults."""

    rules_raw: dict[str, Any] = {}
    conds_raw: dict[str, Any] = {}
    for answer in answers:
        rules_raw.update(answer.get("rules") or {})
        conds_raw.update(answer.get("conds") or {})
    features: dict[str, Any] = {"rules": {}, "conds": {}}
    for rule_id in (u["id"] for u in plan.graph.units.values() if u["kind"] == "rule"):
        raw = rules_raw.get(rule_id) if isinstance(rules_raw.get(rule_id), dict) else {}
        base = _default_rule_features()
        base["category"] = raw.get("category") if raw.get("category") in {"observe", "process"} else "process"
        base["tools"] = [str(t) for t in raw.get("tools", []) if isinstance(t, str)]
        base["speak_to_user"] = bool(raw.get("speak_to_user", False))
        base["llm_required"] = bool(raw.get("llm_required", True))
        base["memory_fields"] = _clean_memory_fields(raw.get("memory_fields"))
        features["rules"][rule_id] = base
    for decide_id, decide in ((u["id"], u) for u in plan.graph.units.values() if u["kind"] == "decide"):
        raw = conds_raw.get(decide_id) if isinstance(conds_raw.get(decide_id), dict) else {}
        expr = _expr_skeleton(decide["cond"])
        leaves = raw.get("leaves") if isinstance(raw.get("leaves"), dict) else {}
        for leaf in _expr_leaves(expr):
            given = leaves.get(leaf["condition_id"]) if isinstance(leaves.get(leaf["condition_id"]), dict) else {}
            leaf["subject"] = _operand(given.get("subject"), "memory")
            leaf["value"] = _operand(given.get("value"), "constant")
            if leaf["subject"]["origin"] == "constant":
                leaf["subject"]["origin"] = "memory"
        features["conds"][decide_id] = {
            "memory_fields": _clean_memory_fields(raw.get("memory_fields")),
            "expr": expr,
            "llm_required": bool(raw.get("llm_required", True)),
        }
    return features


# ---------- validating and repairing the assembled fields ----------


def _validate_and_repair(plan: Structure, features: dict[str, Any]) -> list[str]:
    """Mirror the step 2.1 validation. Fixes what is mechanical (consumers), returns what the model must fix."""

    errors: list[str] = []
    units = set(plan.graph.units)
    records = {**features["rules"], **features["conds"]}
    for record in records.values():
        for item in record["memory_fields"]:
            item["consumers"] = [c for c in dict.fromkeys(item["consumers"]) if c in units]
    for decide_id, record in features["conds"].items():
        ancestors = plan.ancestors(decide_id)
        for leaf in _expr_leaves(record["expr"]):
            if leaf["condition_id"] not in plan.graph.cm:
                errors.append(f"{decide_id}: leaf {leaf['condition_id']} is not in conditions.json")
            for role in ("subject", "value"):
                operand = leaf[role]
                if operand["origin"] != "memory":
                    continue
                producers = [a for a in ancestors if any(m["name"] == operand["ref"] for m in records[a]["memory_fields"])] if operand["ref"] else []
                if not producers:
                    errors.append(
                        f"{decide_id}: memory operand '{operand['ref']}' ({leaf['condition_id']} {role}) is not a memory_fields name of any earlier unit"
                    )
                    continue
                for producer in producers:
                    for item in records[producer]["memory_fields"]:
                        if item["name"] == operand["ref"] and decide_id not in item["consumers"]:
                            item["consumers"].append(decide_id)
    memory_refs = {
        d: {leaf[role]["ref"] for leaf in _expr_leaves(r["expr"]) for role in ("subject", "value") if leaf[role]["origin"] == "memory"}
        for d, r in features["conds"].items()
    }
    for record in records.values():
        for item in record["memory_fields"]:
            item["consumers"] = [c for c in item["consumers"] if c not in memory_refs or item["name"] in memory_refs[c]]
        record["memory_fields"] = [m for m in record["memory_fields"] if m["consumers"]]
    return errors


# ---------- orchestration: one model call per connected flow, with one repair retry ----------

ProgressFn = Callable[[int, int, str], None]


def extract_features(plan: Structure, model: Any, progress: ProgressFn | None = None) -> tuple[dict[str, Any], list[str]]:
    """One model call per connected flow, plus one repair call for flows whose answer fails validation."""

    groups = [g for g in plan.groups() if g]
    answers: list[dict[str, Any]] = []
    for index, group in enumerate(groups):
        if progress:
            progress(index, len(groups), f"Extracting features for Connected Group {index + 1} of {len(groups)}\n({len(group)} units in total)")
        prompt = "Units of this flow:\n" + plan.describe_group(group)
        messages: list[Any] = [SystemMessage(content=SYSTEM_PROMPT), HumanMessage(content=prompt)]
        answer = _parse_json_object(_text_of(model.invoke(messages)))
        for attempt in range(2):
            candidate = _assemble(plan, answers + [answer])
            problems = [e for e in _validate_and_repair(plan, candidate) if any(e.startswith(u) for u in group)]
            if not problems or attempt == 1:
                break
            messages += [
                AIMessage(content=json.dumps(answer, ensure_ascii=False)),
                HumanMessage(content="Fix these problems and answer with the complete JSON object again:\n" + "\n".join(problems)),
            ]
            answer = _parse_json_object(_text_of(model.invoke(messages)))
        answers.append(answer)
    if progress:
        progress(len(groups), len(groups), "Assembling features")
    features = _assemble(plan, answers)
    return features, _validate_and_repair(plan, features)
