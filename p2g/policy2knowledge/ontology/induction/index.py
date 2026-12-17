"""A frozen, in-memory index over one validated extraction result.

Nodes are the extraction's records by ID. Edges are the explicit references between them; each edge keeps the
expression path it was read from. Reverse references and condition owners answer "who uses this" without
another pass. LadybugDB is not involved: this is the validated JSON read directly.
"""

from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field

from ...schemas.kg_extraction.condition import AllOf, AnyOf, Condition, ConditionTree, NotOf
from ...schemas.kg_extraction.entity import AttributeRef, Operand, TypedValue
from ...schemas.kg_extraction.information import Calculation, Claim, Information, Expression
from ...schemas.kg_extraction.relation import InformationRelation, OrderedRelation, ParallelGroup
from ...schemas.kg_extraction.result import Result
from ...schemas.kg_extraction.rule import is_inferred


@dataclass(frozen=True)
class Edge:
    type: str
    src: str
    dst: str
    path: str | None = None
    label: str | None = None
    attribute: str | None = None


@dataclass(frozen=True)
class ConditionUse:
    """One use of a condition: a leaf of its owner's condition expression."""

    condition_id: str
    owner_kind: str
    owner_id: str
    path: str
    negated: bool
    branch: str | None


@dataclass
class GraphIndex:
    result: Result
    nodes: dict[str, str] = field(default_factory=dict)
    edges: list[Edge] = field(default_factory=list)
    reverse: dict[str, list[Edge]] = field(default_factory=lambda: defaultdict(list))
    condition_uses: list[ConditionUse] = field(default_factory=list)
    claims: dict[str, tuple[Claim, Information]] = field(default_factory=dict)
    calculations: dict[str, tuple[Calculation, Information]] = field(default_factory=dict)
    line_text: dict[int, str] = field(default_factory=dict)

    def add(self, edge: Edge) -> None:
        self.edges.append(edge)
        self.reverse[edge.dst].append(edge)

    def edge_counts(self) -> dict[str, int]:
        return dict(sorted(Counter(e.type for e in self.edges).items()))

    def node_counts(self) -> dict[str, int]:
        return dict(sorted(Counter(self.nodes.values()).items()))


def tree_leaves(tree: ConditionTree | None, path: str, negated: bool = False) -> Iterator[tuple[str, str, bool]]:
    """(condition ID, path, negated) for every leaf; `negated` is true under an odd number of `not` groups."""
    if tree is None:
        return
    if isinstance(tree, str):
        yield tree, path, negated
    elif isinstance(tree, NotOf):
        yield from tree_leaves(tree.not_, f"{path}.not", not negated)
    else:
        name, children = ("all", tree.all_) if isinstance(tree, AllOf) else ("any", tree.any_)
        for position, child in enumerate(children):
            yield from tree_leaves(child, f"{path}.{name}[{position}]", negated)


def operand_entity(operand: Operand | None) -> tuple[str, str | None] | None:
    """(entity ID, attribute) of an entity or attribute operand; None for a literal or an absent operand."""
    if operand is None or isinstance(operand, TypedValue):
        return None
    if isinstance(operand, AttributeRef):
        return operand.entity_id, operand.attribute
    return operand, None


def expression_literals(expression: Expression | Operand, path: str) -> Iterator[tuple[TypedValue, str]]:
    if isinstance(expression, Expression):
        for position, operand in enumerate(expression.operands):
            yield from expression_literals(operand, f"{path}.operands[{position}]")
    elif isinstance(expression, TypedValue):
        yield expression, path


def build_index(result: Result) -> GraphIndex:
    index = GraphIndex(result=result)
    nodes = index.nodes
    for kind, records, name in (
        ("rule", result.rules, "rule_id"), ("condition", result.conditions, "condition_id"),
        ("information", result.information, "information_id"), ("issue", result.issues, "issue_id"),
        ("entity", result.entities, "entity_id"), ("scope", result.scopes, "scope_id"),
        ("bundle", result.bundles, "bundle_id"),
    ):
        for record in records:
            nodes[getattr(record, name)] = kind
    for info in result.information:
        for claim in info.claims:
            nodes[claim.claim_id] = "claim"
            index.claims[claim.claim_id] = (claim, info)
            index.add(Edge("HAS_CLAIM", info.information_id, claim.claim_id))
        for calculation in info.calculations:
            nodes[calculation.calculation_id] = "calculation"
            index.calculations[calculation.calculation_id] = (calculation, info)
            index.add(Edge("HAS_CALCULATION", info.information_id, calculation.calculation_id))
    for relation in result.relations:
        nodes[relation.relation_id] = "relation"
        if isinstance(relation, ParallelGroup):
            for member in relation.members:
                index.add(Edge("IN_GROUP", member, relation.relation_id))
        elif isinstance(relation, OrderedRelation):
            index.add(Edge("PRECEDES", relation.from_, relation.to, label=relation.type))
        elif isinstance(relation, InformationRelation):
            index.add(Edge("INFORMS", relation.from_, relation.to, label=relation.type))
    for record in (*result.rules, *result.information, *result.issues, *result.relations):
        for number, text in record.original_line.items():
            index.line_text.setdefault(int(number), text)

    conditions = {c.condition_id: c for c in result.conditions}

    def condition_edges(use: ConditionUse) -> None:
        index.condition_uses.append(use)
        index.add(Edge("USES_CONDITION", use.owner_id, use.condition_id, use.path))
        condition: Condition = conditions[use.condition_id]
        for kind, ref in (("CONDITION_SUBJECT", condition.subject_ref), ("CONDITION_VALUE", condition.value_ref)):
            found = operand_entity(ref)
            if found:
                index.add(Edge(kind, use.owner_id, found[0], use.path, condition.operator, found[1]))

    for rule in result.rules:
        if is_inferred(rule.rule_id):
            continue
        branch = rule.branch or ("yes" if rule.condition is not None else None)
        for leaf, path, negated in tree_leaves(rule.condition, "condition"):
            condition_edges(ConditionUse(leaf, "rule", rule.rule_id, path, negated, branch))
        if rule.scope_id:
            index.add(Edge("IN_SCOPE", rule.rule_id, rule.scope_id))
        for position, participant in enumerate(rule.event.participants if rule.event else ()):
            if found := operand_entity(participant.target):
                index.add(Edge(
                    "PARTICIPANT", rule.rule_id, found[0], f"event.participants[{position}]", participant.role, found[1],
                ))
    for claim, _ in index.claims.values():
        for leaf, path, negated in tree_leaves(claim.condition, "condition"):
            condition_edges(ConditionUse(leaf, "claim", claim.claim_id, path, negated, None))
        if claim.scope_id:
            index.add(Edge("IN_SCOPE", claim.claim_id, claim.scope_id))
        for side, operand in (("CLAIM_SUBJECT", claim.subject), ("CLAIM_OBJECT", claim.object)):
            if found := operand_entity(operand):
                index.add(Edge(side, claim.claim_id, found[0], side.removeprefix("CLAIM_").lower(), claim.predicate, found[1]))
    for calculation, _ in index.calculations.values():
        for leaf, path, negated in tree_leaves(calculation.condition, "condition"):
            condition_edges(ConditionUse(leaf, "calculation", calculation.calculation_id, path, negated, None))
        if calculation.scope_id:
            index.add(Edge("IN_SCOPE", calculation.calculation_id, calculation.scope_id))
        if found := operand_entity(calculation.output):
            index.add(Edge("CALCULATION_OUTPUT", calculation.calculation_id, found[0], "output", None, found[1]))
        for position, ref in enumerate(calculation.inputs):
            if found := operand_entity(ref):
                index.add(Edge("CALCULATION_INPUT", calculation.calculation_id, found[0], f"inputs[{position}]", None, found[1]))
    for bundle in result.bundles:
        for role, ids in (("HAS_MEMBER", bundle.members), ("HAS_TARGET", bundle.targets)):
            for position, member in enumerate(ids):
                index.add(Edge(role, bundle.bundle_id, member, f"{role.removeprefix('HAS_').lower()}s[{position}]"))
                if member.startswith("C_") and role == "HAS_MEMBER":
                    index.condition_uses.append(
                        ConditionUse(member, "bundle", bundle.bundle_id, f"members[{position}]", False, None)
                    )
        if bundle.scope_id:
            index.add(Edge("IN_SCOPE", bundle.bundle_id, bundle.scope_id))
    for scope in result.scopes:
        if scope.parent_id:
            index.add(Edge("PARENT_SCOPE", scope.scope_id, scope.parent_id))
        if scope.entity_id:
            index.add(Edge("SCOPE_ENTITY", scope.scope_id, scope.entity_id))
    for entity in result.entities:
        if entity.scope_id:
            index.add(Edge("IN_SCOPE", entity.entity_id, entity.scope_id))
        for target in entity.ranges_over:
            index.add(Edge("RANGES_OVER", entity.entity_id, target))
    for issue in result.issues:
        for item in issue.item_ids:
            index.add(Edge("CONCERNS", issue.issue_id, item))
    return index
