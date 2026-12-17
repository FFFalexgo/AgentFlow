"""Deterministic semantic validation shared by the extractor (proposed items) and the loader (output files).

Structural validity is not semantic correctness: these checks catch dangling references, impossible shapes,
unbound variables and cycles. They cannot tell whether a record preserves the policy's meaning.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

from ...schemas.kg_extraction.bundle import Bundle, Scope
from ...schemas.kg_extraction.condition import Condition, condition_ids
from ...schemas.kg_extraction.entity import ENTITY_ROLES, AttributeRef, Entity, TypedValue
from ...schemas.kg_extraction.information import Calculation, Claim, Expression
from ...schemas.kg_extraction.rule import is_inferred
from ...schemas.common.source import Evidence
from .graph import cyclic


@dataclass
class Registry:
    """The records a semantic check looks at, keyed by ID. `ids` holds every top-level ID for collision checks."""

    ids: set[str] = field(default_factory=set)
    conditions: dict[str, Condition] = field(default_factory=dict)
    rules: dict[str, Any] = field(default_factory=dict)
    information: dict[str, Any] = field(default_factory=dict)
    entities: dict[str, Entity] = field(default_factory=dict)
    scopes: dict[str, Scope] = field(default_factory=dict)
    bundles: dict[str, Bundle] = field(default_factory=dict)

    def claims(self) -> dict[str, Claim]:
        return {c.claim_id: c for info in self.information.values() for c in info.claims}

    def calculations(self) -> dict[str, Calculation]:
        return {c.calculation_id: c for info in self.information.values() for c in info.calculations}

    def semantic_ids(self) -> set[str]:
        """IDs of semantic records an issue may cite."""
        return {*self.entities, *self.scopes, *self.bundles, *self.claims(), *self.calculations()}


def registry_of(result: Any) -> Registry:
    """A registry over a loaded Result."""
    reg = Registry(
        conditions={c.condition_id: c for c in result.conditions}, rules={r.rule_id: r for r in result.rules},
        information={i.information_id: i for i in result.information},
        entities={e.entity_id: e for e in result.entities}, scopes={s.scope_id: s for s in result.scopes},
        bundles={b.bundle_id: b for b in result.bundles},
    )
    reg.ids = {
        *reg.conditions, *reg.rules, *reg.information, *reg.entities, *reg.scopes, *reg.bundles,
        *(i.issue_id for i in result.issues), *(r.relation_id for r in result.relations),
    }
    return reg


def lines_of(item: Any) -> set[int]:
    """Source lines an item cites: `lines` on a proposal, `original_line` on an output record."""
    lines = getattr(item, "lines", None)
    return set(lines) if lines is not None else {int(n) for n in item.original_line}


def used_conditions(reg: Registry) -> set[str]:
    """Conditions some rule, claim, calculation or bundle uses."""
    used = {c for rule in reg.rules.values() for c in condition_ids(rule.condition)}
    used |= {c for claim in reg.claims().values() for c in condition_ids(claim.condition)}
    used |= {c for calc in reg.calculations().values() for c in condition_ids(calc.condition)}
    used |= {m for bundle in reg.bundles.values() for m in (*bundle.members, *bundle.targets) if m.startswith("C_")}
    return used


def _operand_entity(operand: Any) -> str | None:
    if isinstance(operand, AttributeRef):
        return operand.entity_id
    return None if isinstance(operand, TypedValue) or operand is None else operand


def _expression_entities(expression: Any) -> list[str]:
    if isinstance(expression, Expression):
        return [e for operand in expression.operands for e in _expression_entities(operand)]
    entity = _operand_entity(expression)
    return [entity] if entity else []


def check(reg: Registry, line_error: Callable[[int], str | None] = lambda line: None) -> list[tuple[str, str]]:
    """Return (owner ID, problem) pairs; the owner is the item to repair or the record that holds the problem."""
    problems: list[tuple[str, str]] = []
    claims, calculations = reg.claims(), reg.calculations()
    inferred_rules = {r for r in reg.rules if is_inferred(r)}
    bound = {v for scope in reg.scopes.values() for v in scope.variables}
    bound |= {e.entity_id for e in reg.entities.values() if e.ranges_over}

    def fail(owner: str, message: str) -> None:
        problems.append((owner, message))

    def entity(owner: str, entity_id: str | None, what: str) -> None:
        if entity_id is None:
            return
        found = reg.entities.get(entity_id)
        if found is None:
            fail(owner, f"{what} references unknown entity {entity_id}")
        elif found.kind == "variable" and entity_id not in bound:
            fail(owner, f"{what} uses variable {entity_id}, which no scope declares and which ranges over nothing")

    def scope(owner: str, scope_id: str | None) -> None:
        if scope_id is not None and scope_id not in reg.scopes:
            fail(owner, f"references unknown scope {scope_id}")

    def tree(owner: str, condition: Any, what: str) -> None:
        missing = sorted(set(condition_ids(condition)) - set(reg.conditions))
        if missing:
            fail(owner, f"{what} references unknown condition IDs {missing}")

    def evidence(owner: str, entries: Iterable[Evidence], within: set[int] | None = None) -> None:
        for entry in entries:
            if error := line_error(entry.line):
                fail(owner, f"evidence line {entry.line}: {error}")
            elif within is not None and entry.line not in within:
                fail(owner, f"evidence line {entry.line} is not one of the item's lines {sorted(within)}")

    seen = set(reg.ids)
    for info_id, info in reg.information.items():
        for record_id in [c.claim_id for c in info.claims] + [c.calculation_id for c in info.calculations]:
            if record_id in seen:
                fail(info_id, f"Duplicate ID {record_id}")
            seen.add(record_id)

    for entity_id, found in reg.entities.items():
        evidence(entity_id, found.evidence)
        scope(entity_id, found.scope_id)
        if found.ranges_over and found.kind != "variable":
            fail(entity_id, "only a variable ranges over other entities")
        for target in found.ranges_over:
            if target == entity_id or (target in reg.entities and reg.entities[target].kind == "variable"):
                fail(entity_id, f"ranges_over {target} must be a non-variable entity")
            elif target not in reg.entities:
                fail(entity_id, f"ranges_over references unknown entity {target}")

    for scope_id, found in reg.scopes.items():
        evidence(scope_id, found.evidence)
        if found.parent_id is not None and found.parent_id not in reg.scopes:
            fail(scope_id, f"references unknown parent scope {found.parent_id}")
        if found.entity_id is not None and found.entity_id not in reg.entities:
            fail(scope_id, f"references unknown entity {found.entity_id}")
        for variable in found.variables:
            if variable not in reg.entities or reg.entities[variable].kind != "variable":
                fail(scope_id, f"declares {variable}, which is not a known variable")
    for node in sorted(cyclic({s: [p.parent_id] if p.parent_id else [] for s, p in reg.scopes.items()})):
        fail(node, "scope parents form a cycle")

    for condition_id, condition in reg.conditions.items():
        evidence(condition_id, condition.evidence)
        for scope_id in condition.scope_ids:
            scope(condition_id, scope_id)
        for ref in (condition.subject_ref, condition.value_ref):
            entity(condition_id, _operand_entity(ref) if ref is not None else None, "condition")
        if condition.quantifier is not None:
            subject = _operand_entity(condition.subject_ref)
            if subject in reg.entities and reg.entities[subject].kind != "variable":
                fail(condition_id, f"quantifier {condition.quantifier} needs subject_ref to be a variable, not {subject}")

    for rule_id, rule in reg.rules.items():
        scope(rule_id, rule.scope_id)
        if rule.event is None:
            continue
        within = lines_of(rule)
        for participant in rule.event.participants:
            entity(rule_id, _operand_entity(participant.target), f"{participant.role} participant")
            if participant.role in ENTITY_ROLES and isinstance(participant.target, TypedValue):
                fail(rule_id, f"role {participant.role} needs an entity or attribute, not a literal")
            if participant.evidence is not None:
                evidence(rule_id, [participant.evidence], within)

    for info_id, info in reg.information.items():
        within = lines_of(info)
        for claim in info.claims:
            entity(info_id, _operand_entity(claim.subject), f"{claim.claim_id} subject")
            entity(info_id, _operand_entity(claim.object), f"{claim.claim_id} object")
            tree(info_id, claim.condition, claim.claim_id)
            scope(info_id, claim.scope_id)
            evidence(info_id, claim.evidence, within)
        for calc in info.calculations:
            entity(info_id, _operand_entity(calc.output), f"{calc.calculation_id} output")
            for ref in calc.inputs:
                entity(info_id, _operand_entity(ref), f"{calc.calculation_id} input")
            for found in _expression_entities(calc.expression):
                entity(info_id, found, f"{calc.calculation_id} expression")
            tree(info_id, calc.condition, calc.calculation_id)
            scope(info_id, calc.scope_id)
            evidence(info_id, calc.evidence, within)

    pools = {"R_": reg.rules, "C_": reg.conditions, "CL": claims, "B_": reg.bundles}
    for bundle_id, bundle in reg.bundles.items():
        evidence(bundle_id, bundle.evidence)
        scope(bundle_id, bundle.scope_id)
        for role, ids in (("member", bundle.members), ("target", bundle.targets)):
            for ref in ids:
                if ref not in pools[ref[:2]]:
                    fail(bundle_id, f"{role} {ref} is unknown")
                elif ref == bundle_id:
                    fail(bundle_id, f"{role} {ref} is the bundle itself")
                elif ref in inferred_rules:
                    fail(bundle_id, f"{role} {ref} is an inferred rule, which holds no source knowledge")
                elif ref.startswith("C_") and (role == "target" or bundle.kind == "alternatives"):
                    fail(bundle_id, f"{role} {ref} is a condition; a {bundle.kind} bundle takes rules, claims and bundles")
        if set(bundle.members) & set(bundle.targets):
            fail(bundle_id, "an item cannot be both a member and a target")
    for node in sorted(cyclic({
        b: [m for m in (*bundle.members, *bundle.targets) if m.startswith("B_")] for b, bundle in reg.bundles.items()
    })):
        fail(node, "bundle members form a cycle")
    return problems


def unresolved_claim_findings(result: Any) -> tuple[list[str], list[str]]:
    """(errors, warnings) for claims whose condition_status is "unresolved".

    Only a final result is checked: intermediate extraction and reconciliation may hold unresolved claims
    whose issue is still to come. An unresolved claim stays in the output; it is acceptable when a non-"uncovered"
    issue lists its claim ID in item_ids. Unresolved evidence spans are not semantic uncertainty and are ignored here.
    """
    cited = {i for issue in result.issues if issue.kind != "uncovered" for i in issue.item_ids}
    errors: list[str] = []
    warnings: list[str] = []
    for info in result.information:
        for claim in info.claims:
            if claim.condition_status != "unresolved":
                continue
            if claim.claim_id in cited:
                warnings.append(f"{claim.claim_id}: condition is unresolved; see the issue that cites it")
            else:
                errors.append(f"{claim.claim_id}: condition is unresolved but no issue lists it in item_ids")
    return errors, warnings
