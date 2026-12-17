"""Cross-record validation: references, duplicates, line citations and relation consistency.

Proposed items (model replies) and complete persisted results are checked separately on purpose: a reply may
legitimately cite items that arrive in a later call, a persisted result may not.
"""

from collections import Counter
from collections.abc import Iterable
import warnings

from ...schemas.kg_extraction.bundle import Bundle, Scope
from ...schemas.kg_extraction.condition import Condition, condition_ids
from ...schemas.kg_extraction.entity import Entity
from ...schemas.kg_extraction.protocol import (
    RELATIONS, Item, ProposedInformation, ProposedInformationRelation, ProposedIssue, ProposedOrderedRelation,
    ProposedParallelGroup, ProposedRule, endpoints, item_id,
)
from ...schemas.kg_extraction.relation import SOURCE_KINDS, InformationRelation, OrderedRelation, ParallelGroup
from ...schemas.kg_extraction.result import Result
from ...schemas.kg_extraction.rule import is_inferred
from ...schemas.common.source import SourceIndex
from .graph import on_cycle
from .semantic import Registry, check, registry_of, unresolved_claim_findings


def line_of(identifier: str) -> int:
    """Source line encoded in a rule or information ID, e.g. R_L0012_01 -> 12."""
    return int(identifier.split("_")[1].lstrip("L"))


def source_line_error(index: SourceIndex, line: int) -> str | None:
    """Why a cited line cannot hold evidence, or None."""
    if not 1 <= line <= len(index.lines):
        return f"is outside 1-{len(index.lines)}"
    return None if index.lines[line - 1].text.strip() else "is blank"


def check_item(item: Item, others: dict[str, Item], index: SourceIndex, first: int, last: int) -> None:
    """Item-level checks against the accepted items; raises ValueError."""
    identifier = item_id(item)
    if identifier in others:
        raise ValueError(f"Duplicate ID {identifier}")
    if isinstance(item, Condition):
        return
    if any(not 1 <= n <= len(index.lines) for n in item.lines):
        raise ValueError(f"{identifier} cites a line outside 1-{len(index.lines)}")
    if not any(index.lines[n - 1].text.strip() for n in item.lines):
        raise ValueError(f"{identifier} cites only blank lines")
    if not first <= item.lines[0] <= last:
        raise ValueError(f"{identifier} first line {item.lines[0]} must lie within {first}-{last}")


def proposal_registry(items: dict[str, Item]) -> Registry:
    reg = Registry(ids=set(items))
    for identifier, item in items.items():
        pool = (
            reg.conditions if isinstance(item, Condition) else reg.rules if isinstance(item, ProposedRule)
            else reg.information if isinstance(item, ProposedInformation) else reg.entities if isinstance(item, Entity)
            else reg.scopes if isinstance(item, Scope) else reg.bundles if isinstance(item, Bundle) else None
        )
        if pool is not None:
            pool[identifier] = item
    return reg


def forward_reason(item: Item, last: int) -> str | None:
    """Why a relation or bundle must wait for a later call, or None."""
    if isinstance(item, Bundle):
        later = [i for i in (*item.members, *item.targets) if line_of(i) > last]
    elif isinstance(item, RELATIONS):
        later = [i for i in endpoints(item) if line_of(i) > last]
    else:
        return None
    return f"Links item(s) {later} after line {last}; a later call may add it" if later else None


def uncovered_lines(items: Iterable[Item], index: SourceIndex, first: int, last: int) -> list[int]:
    """Lines in first-last that no rule, information item or issue cites and that carry content."""
    covered = {
        n for item in items
        if isinstance(item, (ProposedRule, ProposedInformation, ProposedIssue)) for n in item.lines
    }
    return [n for n in range(first, last + 1) if n not in covered and not index.is_structural(n)]


def uncovered_issues(lines: list[int]) -> dict[str, Item]:
    """Lines still unaccounted for after the model's last chance become review issues."""
    issues = [
        ProposedIssue(
            issue_id=f"Q_L{n:04d}_00", kind="uncovered", item_ids=[], lines=[n],
            description="No extracted item cites this line; check whether it holds rule content.",
        )
        for n in lines
    ]
    return {issue.issue_id: issue for issue in issues}


def relation_errors(items: dict[str, Item]) -> dict[str, str]:
    """Checks between relations: duplicates, contradictions and cycles.

    Each error is charged to the later item in `items`, so a new item is repaired rather
    than an accepted one.
    """
    position = {identifier: n for n, identifier in enumerate(items)}
    relations = [(i, r) for i, r in items.items() if isinstance(r, RELATIONS)]
    ordered = {i: r for i, r in relations if isinstance(r, ProposedOrderedRelation)}
    errors: dict[str, str] = {}
    seen: dict[tuple[str, ...], str] = {}
    for identifier, relation in relations:
        key = (relation.type, *sorted(relation.members)) if isinstance(relation, ProposedParallelGroup) \
            else (relation.type, relation.from_, relation.to)
        if key in seen:
            errors[identifier] = f"Repeats relation {seen[key]}"
        else:
            seen[key] = identifier
    pairs: dict[tuple[str, str], str] = {}
    for identifier, relation in ordered.items():
        other = pairs.setdefault((relation.from_, relation.to), identifier)
        if ordered[other].type != relation.type:
            errors.setdefault(identifier, f"{relation.from_} -> {relation.to} is both sequential and conditional (see {other})")
    for group_id, group in relations:
        if not isinstance(group, ProposedParallelGroup):
            continue
        for identifier, relation in ordered.items():
            if {relation.from_, relation.to} <= set(group.members):
                later = max(group_id, identifier, key=position.__getitem__)
                errors.setdefault(later, f"{identifier} orders members of parallel group {group_id}")
    for edges in (
        {i: (r.from_, r.to) for i, r in ordered.items()},
        {i: (r.from_, r.to) for i, r in relations if isinstance(r, ProposedInformationRelation) and r.to.startswith("I_")},
    ):
        cycle = on_cycle(edges)
        for identifier in cycle:
            errors.setdefault(identifier, f"Relations {cycle} form a cycle")
    return errors


def reference_errors(items: dict[str, Item], index: SourceIndex) -> dict[str, str]:
    """Why each proposed item is invalid against the others, keyed by item ID."""
    conditions = {i for i, item in items.items() if isinstance(item, Condition)}
    registry = proposal_registry(items)
    semantic = registry.semantic_ids()
    errors: dict[str, str] = {}
    for identifier, item in items.items():
        if isinstance(item, ProposedRule):
            missing = sorted(set(condition_ids(item.condition)) - conditions)
            if missing:
                errors[identifier] = f"Rule references unknown condition IDs {missing}"
        elif isinstance(item, ProposedIssue):
            missing = sorted(i for i in item.item_ids if i not in items and i not in semantic)
            if missing:
                errors[identifier] = f"Issue references unknown item IDs {missing}"
        elif isinstance(item, RELATIONS):
            missing = sorted(i for i in endpoints(item) if i not in items)
            if missing:
                errors[identifier] = f"Relation references unknown item IDs {missing}"
                continue
            inferred = [i for i in endpoints(item) if is_inferred(i)]
            gate = isinstance(item, ProposedOrderedRelation) and item.type == "conditional"
            if inferred and not (gate and inferred == [item.to]):
                errors[identifier] = f"{inferred[0]} is an inferred rule: only a conditional relation may lead to it, and no relation may leave it"
                continue
            if isinstance(item, ProposedInformationRelation):
                source = items[item.from_]
                allowed = SOURCE_KINDS[item.type]
                if isinstance(source, ProposedInformation) and source.kind not in allowed:
                    errors[identifier] = f"{item.type} must start at {' or '.join(allowed)} information; {item.from_} is {source.kind}"
            elif isinstance(item, ProposedOrderedRelation) and item.via_condition is not None:
                target = items[item.to]
                if isinstance(target, ProposedRule) and item.via_condition not in condition_ids(target.condition):
                    errors[identifier] = f"via_condition {item.via_condition} is not in the condition of {item.to}"
                elif isinstance(target, ProposedRule) and item.branch != target.branch:
                    errors[identifier] = f"branch {item.branch} does not match the branch {target.branch} of {item.to}"
    for identifier, error in relation_errors(items).items():
        errors.setdefault(identifier, error)
    for owner, message in check(registry, lambda line: source_line_error(index, line)):
        errors.setdefault(owner, message)
    return errors


def result_errors(result: Result, line_count: int | None = None) -> list[str]:
    """Problems in a complete persisted result: duplicate IDs, dangling references and invalid relations."""
    rules = {r.rule_id: r for r in result.rules}
    conditions = {c.condition_id for c in result.conditions}
    information = {i.information_id: i for i in result.information}
    issues = {i.issue_id for i in result.issues}
    registry = registry_of(result)
    counts = Counter([
        *rules, *conditions, *information, *issues, *(r.relation_id for r in result.relations),
        *registry.entities, *registry.scopes, *registry.bundles,
    ])
    errors = [f"duplicate id: {i}" for i, n in counts.items() if n > 1]
    semantic = registry.semantic_ids()
    errors += [
        f"{owner}: {message}" for owner, message in check(
            registry, lambda n: None if line_count is None or 1 <= n <= line_count else f"is outside 1-{line_count}",
        )
    ]
    unresolved_errors, unresolved_warnings = unresolved_claim_findings(result)
    errors += unresolved_errors
    for message in unresolved_warnings:
        warnings.warn(message, stacklevel=2)
    for rule in result.rules:
        missing = sorted(set(condition_ids(rule.condition)) - conditions)
        if missing:
            errors.append(f"{rule.rule_id}: unknown conditions {missing}")
    for issue in result.issues:
        missing = sorted(set(issue.item_ids) - set(rules) - set(information) - issues - semantic)
        if missing:
            errors.append(f"{issue.issue_id}: unknown items {missing}")
    for relation in result.relations:
        if isinstance(relation, ParallelGroup):
            ends = relation.members
        else:
            ends = [relation.from_, relation.to]
        missing = sorted(set(ends) - set(rules) - set(information))
        if missing:
            errors.append(f"{relation.relation_id}: unknown endpoints {missing}")
            continue
        gate = isinstance(relation, OrderedRelation) and relation.type == "conditional"
        inferred = [i for i in ends if is_inferred(i)]
        if inferred and not (gate and inferred == [relation.to]):
            errors.append(f"{relation.relation_id}: only a conditional relation may lead to inferred rule {inferred[0]}")
        if isinstance(relation, InformationRelation):
            kind = information[relation.from_].kind
            if kind not in SOURCE_KINDS[relation.type]:
                errors.append(f"{relation.relation_id}: {relation.type} cannot start at {kind} information")
        elif isinstance(relation, OrderedRelation) and relation.via_condition is not None:
            target = rules[relation.to]
            if relation.via_condition not in condition_ids(target.condition):
                errors.append(f"{relation.relation_id}: via_condition {relation.via_condition} is not in {relation.to}")
            # 2.3 files have no branch; an absent branch means "yes".
            elif (relation.branch or "yes") != (target.branch or "yes"):
                errors.append(f"{relation.relation_id}: branch {relation.branch} does not match {relation.to}")
    return errors
