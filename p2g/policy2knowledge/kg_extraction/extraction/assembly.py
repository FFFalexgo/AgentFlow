"""Result assembly: merge duplicate conditions, turn line citations into source text and resolve evidence."""

import warnings

from pydantic import TypeAdapter

from ..evidence import resolve_all
from ...schemas.kg_extraction.bundle import Bundle, Scope
from ...schemas.kg_extraction.condition import Condition, rename_conditions
from ...schemas.kg_extraction.entity import Entity
from ...schemas.kg_extraction.information import Information
from ...schemas.kg_extraction.issue import Issue
from ...schemas.kg_extraction.protocol import RELATIONS, Item, ProposedInformation, ProposedIssue, ProposedRule
from ...schemas.kg_extraction.relation import Relation
from ...schemas.kg_extraction.result import Result
from ...schemas.kg_extraction.rule import Rule
from ...schemas.common.source import SourceIndex
from ..validation.references import source_line_error
from ..validation.semantic import check, registry_of, unresolved_claim_findings


OUTPUT_RELATION = TypeAdapter(Relation)


def original_lines(index: SourceIndex, lines: list[int]) -> dict[str, str]:
    return {
        str(n): index.lines[n - 1].text
        for n in sorted(set(lines)) if index.lines[n - 1].text.strip()
    }


def _relation(index: SourceIndex, relation: Item, renamed: dict[str, str]) -> Relation:
    data = relation.model_dump(mode="json", by_alias=True, exclude={"lines"}, exclude_none=True)
    if "via_condition" in data:
        data["via_condition"] = renamed.get(data["via_condition"], data["via_condition"])
    return OUTPUT_RELATION.validate_python({**data, "original_line": original_lines(index, relation.lines)})


def _merge_occurrences(occurrences: list[Condition]) -> Condition:
    """One reusable check keeps the evidence and scope of every place it was stated."""
    first = occurrences[0]
    if len(occurrences) == 1:
        return first
    evidence = list({(e.line, e.mention): e for c in occurrences for e in c.evidence}.values())
    scopes = list(dict.fromkeys(s for c in occurrences for s in c.scope_ids))
    return first.model_copy(update={"evidence": evidence, "scope_ids": scopes})


def assemble(items: dict[str, Item], index: SourceIndex) -> Result:
    """Build the persisted Result from the accepted items; raise ValueError if deduplication broke a reference."""
    conditions = sorted(
        (i for i in items.values() if isinstance(i, Condition)), key=lambda c: c.condition_id,
    )
    canonical: dict[tuple[str, ...], Condition] = {}
    renamed: dict[str, str] = {}
    occurrences: dict[str, list[Condition]] = {}
    for condition in conditions:
        kept = canonical.setdefault(condition.key(), condition)
        occurrences.setdefault(kept.condition_id, [kept])
        if kept is not condition:
            renamed[condition.condition_id] = kept.condition_id
            occurrences[kept.condition_id].append(condition)
    merged = [_merge_occurrences(occurrences[c.condition_id]) for c in canonical.values()]
    rules = [i for i in items.values() if isinstance(i, ProposedRule)]
    information = [i for i in items.values() if isinstance(i, ProposedInformation)]
    issues = [i for i in items.values() if isinstance(i, ProposedIssue)]
    relations = [i for i in items.values() if isinstance(i, RELATIONS)]

    def remap(record):
        if hasattr(record, "condition"):
            record = record.model_copy(update={"condition": rename_conditions(record.condition, renamed)})
        return record

    def bundle(b: Bundle) -> Bundle:
        members, targets = (list(dict.fromkeys(renamed.get(m, m) for m in ids)) for ids in (b.members, b.targets))
        return Bundle.model_validate({**b.model_dump(mode="json"), "members": members, "targets": targets})

    result = Result(
        rules=[
            resolve_all(index, Rule(
                rule_id=r.rule_id, original_line=original_lines(index, r.lines),
                condition=rename_conditions(r.condition, renamed), branch=r.branch, action=r.action,
                event=r.event, scope_id=r.scope_id,
            ))
            for r in sorted(rules, key=lambda r: (r.lines[0], r.rule_id))
        ],
        conditions=[resolve_all(index, c) for c in merged],
        information=[
            resolve_all(index, Information(
                information_id=i.information_id, kind=i.kind, text=i.text,
                original_line=original_lines(index, i.lines),
                claims=[remap(c) for c in i.claims], calculations=[remap(c) for c in i.calculations],
            ))
            for i in sorted(information, key=lambda i: (i.lines[0], i.information_id))
        ],
        issues=[
            Issue(
                issue_id=i.issue_id, kind=i.kind, description=i.description,
                item_ids=i.item_ids, original_line=original_lines(index, i.lines),
            )
            for i in sorted(issues, key=lambda i: (i.lines[0], i.issue_id))
        ],
        relations=[
            _relation(index, r, renamed)
            for r in sorted(relations, key=lambda r: (r.lines[0], r.relation_id))
        ],
        entities=[
            resolve_all(index, e) for e in sorted(
                (i for i in items.values() if isinstance(i, Entity)), key=lambda e: (e.lines[0], e.entity_id),
            )
        ],
        scopes=[
            resolve_all(index, s) for s in sorted(
                (i for i in items.values() if isinstance(i, Scope)), key=lambda s: (s.lines[0], s.scope_id),
            )
        ],
        bundles=[
            resolve_all(index, bundle(b)) for b in sorted(
                (i for i in items.values() if isinstance(i, Bundle)), key=lambda b: (b.lines[0], b.bundle_id),
            )
        ],
    )
    # Deduplication and evidence resolution must leave every reference valid.
    if problems := check(registry_of(result), lambda line: source_line_error(index, line)):
        raise ValueError("Semantic validation failed: " + "; ".join(f"{owner}: {message}" for owner, message in problems))
    # Final validation only: earlier phases may still hold an unresolved claim whose issue is not written yet.
    unresolved_errors, unresolved_warnings = unresolved_claim_findings(result)
    if unresolved_errors:
        raise ValueError("Semantic validation failed: " + "; ".join(unresolved_errors))
    for message in unresolved_warnings:
        warnings.warn(message, stacklevel=2)
    return result
