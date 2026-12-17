"""Graph-level checks: cycles and traversals over relations, scope parents and bundle members."""

from typing import Any

from ...schemas.kg_extraction.relation import OrderedRelation


def cyclic(graph: dict[str, list[str]]) -> set[str]:
    """Nodes that lie on a directed cycle."""

    def reaches(start: str, goal: str) -> bool:
        seen: set[str] = set()
        stack = list(graph.get(start, ()))
        while stack:
            node = stack.pop()
            if node == goal:
                return True
            if node not in seen:
                seen.add(node)
                stack.extend(graph.get(node, ()))
        return False

    return {node for node in graph if reaches(node, node)}


def on_cycle(edges: dict[str, tuple[str, str]]) -> list[str]:
    """IDs of the edges that lie on a directed cycle."""
    graph: dict[str, set[str]] = {}
    for start, end in edges.values():
        graph.setdefault(start, set()).add(end)

    def reaches(start: str, goal: str) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            node = stack.pop()
            if node == goal:
                return True
            if node not in seen:
                seen.add(node)
                stack.extend(graph.get(node, ()))
        return False

    return [identifier for identifier, (start, end) in edges.items() if reaches(end, start)]


def governing_context(result: Any, rule_id: str) -> dict[str, list[Any]]:
    """What governs a rule, without repeating it on the rule.

    scopes: the rule's scope and its parents, innermost first. gates: (via_condition, branch, relation_id)
    of every conditional relation on a path to the rule; sequential relations are walked through but are
    not conditions. bundles: (bundle_id, "member" | "target") for every bundle that composes the rule.
    """
    rules = {r.rule_id: r for r in result.rules}
    scopes = {s.scope_id: s for s in result.scopes}
    chain: list[str] = []
    current = rules[rule_id].scope_id
    while current is not None and current not in chain:
        chain.append(current)
        current = scopes[current].parent_id if current in scopes else None
    incoming: dict[str, list[OrderedRelation]] = {}
    for relation in result.relations:
        if isinstance(relation, OrderedRelation):
            incoming.setdefault(relation.to, []).append(relation)
    gates: list[tuple[str, str, str]] = []
    seen, stack = {rule_id}, [rule_id]
    while stack:
        for relation in incoming.get(stack.pop(), ()):
            if relation.type == "conditional":
                gates.append((relation.via_condition, relation.branch or "yes", relation.relation_id))
            if relation.from_ not in seen:
                seen.add(relation.from_)
                stack.append(relation.from_)
    bundles = [
        (b.bundle_id, role) for b in result.bundles
        for role, ids in (("member", b.members), ("target", b.targets)) if rule_id in ids
    ]
    return {"scopes": chain, "gates": sorted(gates, key=lambda g: g[2]), "bundles": bundles}
