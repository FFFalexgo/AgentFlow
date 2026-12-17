"""Steps 4-5 of the node-construction flow: the nodes of the merge result, their order and ids, the structure check and node.json."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from construction.graph_builder import Graph
from construction.scoring import Scorer


class Node:
    def __init__(self, units: list[dict[str, Any]]) -> None:
        self.units = units
        self.next: list[Node] = []
        self.group = -1
        self.line: float = 0
        self.ev: dict[str, Any] = {}
        self.nid = ""


def node_category(units: list[dict[str, Any]]) -> str:
    if any(u["kind"] == "decide" for u in units):
        return "decide"
    return "process" if any(u["kind"] == "rule" and u["category"] == "process" for u in units) else "observe"


def build_nodes(partition: list[list[list[dict[str, Any]]]], graph: Graph, scorer: Scorer) -> list[Node]:
    nodes: list[Node] = []
    owner: dict[str, Node] = {}
    for chain in partition:
        for units in chain:
            node = Node(units)
            nodes.append(node)
            for unit in units:
                owner[unit["id"]] = node
    for node in nodes:
        tail = node.units[-1]
        for edge in graph.succ[tail["id"]]:
            target = owner.get(edge["to"])
            if target is not None and target is not node:
                node.next.append(target)
        node.group = next((i for i, g in enumerate(graph.groups) if node.units[0]["id"] in g["ids"]), -1)
        node.line = min(u["line"] for u in node.units)
        node.ev = scorer.evaluate(node.units)
    ordered: list[Node] = []
    for index in range(len(graph.groups)):
        members = [n for n in nodes if n.group == index]
        indegree = {id(n): 0 for n in members}
        for node in members:
            for target in node.next:
                indegree[id(target)] += 1
        ready = [n for n in members if indegree[id(n)] == 0]
        while ready:
            ready.sort(key=lambda n: (n.line, n.units[0]["id"]))
            node = ready.pop(0)
            ordered.append(node)
            for target in node.next:
                indegree[id(target)] -= 1
                if indegree[id(target)] == 0:
                    ready.append(target)
    for i, node in enumerate(ordered):
        node.nid = f"N_{i + 1:02d}"
    return ordered


def validate_nodes(nodes: list[Node], graph: Graph) -> list[str]:
    """Step 5 check: the merge result must still be a valid partition of the units."""

    errors: list[str] = []
    owner: dict[str, Node] = {}
    for node in nodes:
        for unit in node.units:
            if unit["id"] in owner:
                errors.append(f"{unit['id']} appears in several nodes")
            owner[unit["id"]] = node
    errors.extend(f"{uid} is not in any node" for uid in graph.units if uid not in owner)
    for node in nodes:
        for i, unit in enumerate(node.units):
            first, last = i == 0, i == len(node.units) - 1
            successors = graph.succ[unit["id"]]
            if not last and not (len(successors) == 1 and successors[0]["to"] == node.units[i + 1]["id"]):
                errors.append(f"{node.nid}: {unit['id']} to {node.units[i + 1]['id']} is not a chain edge")
            if not first and len(graph.pred[unit["id"]]) != 1:
                errors.append(f"{node.nid}: non-head unit {unit['id']} does not have in-degree 1")
            if not last and len(successors) != 1:
                errors.append(f"{node.nid}: non-tail unit {unit['id']} does not have out-degree 1")
    for edge in graph.edges:
        a, b = owner.get(edge["from"]), owner.get(edge["to"])
        if a and b and a is not b and (a.units[-1]["id"] != edge["from"] or b.units[0]["id"] != edge["to"]):
            errors.append(f"Cross-node edge {edge['from']} → {edge['to']} does not go from a tail to a head")
    indegree = {id(n): 0 for n in nodes}
    for node in nodes:
        for target in node.next:
            indegree[id(target)] += 1
    queue = [n for n in nodes if indegree[id(n)] == 0]
    seen = 0
    while queue:
        node = queue.pop()
        seen += 1
        for target in node.next:
            indegree[id(target)] -= 1
            if indegree[id(target)] == 0:
                queue.append(target)
    if seen != len(nodes):
        errors.append("The node graph has a cycle")
    return errors


def round4(value: float) -> float:
    """Round half up to 4 decimals, like the earlier front-end toFixed(4)."""
    return float(Decimal(value).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))


def node_json(nodes: list[Node]) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "nodes": [
            {
                "node_id": n.nid,
                "category": node_category(n.units),
                "agent_type": "no_llm" if n.ev["noLLM"] else "deepagent",
                "rule_ids": [u["id"] for u in n.units if u["kind"] == "rule"],
                "decide": next((u["id"] for u in n.units if u["kind"] == "decide"), None),
                "p_node": round4(n.ev["p"]),
                "next": [m.nid for m in n.next],
            }
            for n in nodes
        ],
    }
