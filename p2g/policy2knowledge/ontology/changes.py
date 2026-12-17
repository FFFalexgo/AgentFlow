"""The typed changeset of a candidate against its base release.

Elements are compared on what they mean, not on how often they were seen: statuses, reasons, provenance and counts are
left out of the comparison, and evidence is compared separately. An occurrence of a changed or retired source is
revoked unless the same record states it with the same evidence again. High-impact changes (what a released element
means, or whether it exists) need an explicit decision; everything else is listed for review and revalidation.
"""

from collections import defaultdict
import json
from typing import Any

from ..schemas.ontology.common import OccurrenceRef
from ..schemas.ontology.patterns import PatternsFile
from ..schemas.ontology.release import (
    Change, ChangeKind, Changeset, Dependency, InventoryEntry, ReleaseMappingsFile, ReviewDecision, ValidationRequirement,
)
from .elements import element_index, references
from .update import IDENTITY_DECISIONS, Candidate, Release

IGNORED = {"occurrences", "documents", "count", "support", "provenance", "status", "reasons", "definition_source"}
HIGH_FIELDS = {"kind", "label", "relation", "child", "parent", "closed", "level", "justification", "about", "argument"}
LOCAL_FIELDS = {"operator", "value", "negated", "target", "kind"}
# Elements whose removal changes the shared ontology; a local constraint only mirrors its KG rule.
Key = tuple[str, str, str]


def strip(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: strip(v) for k, v in value.items() if k not in IGNORED}
    if isinstance(value, list):
        return [strip(v) for v in value]
    return value


def canonical(element: Any) -> dict[str, Any]:
    return strip(element.model_dump(mode="json", exclude_none=True))


def _text(value: Any) -> str | None:
    return None if value is None else json.dumps(value, sort_keys=True, ensure_ascii=False)


def _support(element: Any) -> dict[Key, tuple[OccurrenceRef, str]]:
    return {
        (s.at.input_id, s.at.record_id, s.at.path or ""): (s.at, json.dumps([e.model_dump(mode="json") for e in s.evidence], sort_keys=True))
        for s in element.provenance.sources
    }


def support_delta(old: Any, new: Any, renewed: set[str]) -> tuple[list[OccurrenceRef], list[OccurrenceRef]]:
    """Revoked and added occurrences. `renewed`: sources whose base evidence is stale (changed or retired)."""
    before, after = _support(old), _support(new) if new is not None else {}
    revoked = [at for k, (at, ev) in sorted(before.items()) if k not in after or k[0] in renewed and after[k][1] != ev]
    added = [at for k, (at, ev) in sorted(after.items()) if k not in before or k[0] in renewed and before[k][1] != ev]
    return revoked, added


def _targets(mappings: ReleaseMappingsFile | None) -> dict[tuple[str, str, str, str], str | None]:
    if mappings is None:
        return {}
    return {
        (m.at.input_id, m.at.record_id, m.at.path or "", m.candidate_id): m.target.element_id if m.target else None
        for m in mappings.mappings
    }


def diff(base: Release | None, candidate: Candidate, decisions: list[ReviewDecision], patterns: PatternsFile) -> Changeset:
    new = element_index(candidate.ontology)
    old = element_index(base.ontology) if base else {}
    sources = candidate.ontology.sources
    renewed = {s.input_id for s in sources if s.change in ("changed", "retired")}
    by_element: dict[str, list[ReviewDecision]] = defaultdict(list)
    for d in decisions:
        if d.element_id:
            by_element[d.element_id].append(d)
        if d.into:
            by_element[d.into].append(d)
        if d.split:
            by_element[d.split.element_id].append(d)
    identity_gone = {d.element_id: d for d in decisions if d.action in ("merge", "retire")}
    entries = {e.element_id: e for e in candidate.review.entries}
    old_targets, new_targets = _targets(base.mappings if base else None), _targets(candidate.mappings)
    moved = sorted(k for k in set(old_targets) | set(new_targets) if old_targets.get(k) != new_targets.get(k))
    old_members = {i.element_id: set(i.members) for i in base.ontology.identities} if base else {}
    new_members = {i.element_id: set(i.members) for i in candidate.ontology.identities}

    changes: list[Change] = []

    def add(kind: ChangeKind, element_id: str, element_kind: str, high: bool, *, fields: list[str] | None = None, before: Any = None,
            after: Any = None, revoked: list[OccurrenceRef] | None = None, added: list[OccurrenceRef] | None = None,
            resolving: tuple[str, ...] = ()) -> None:
        decided = sorted({d.decision_id for d in by_element.get(element_id, []) if d.action in resolving})
        affected = [
            OccurrenceRef(input_id=k[0], record_id=k[1], path=k[2] or None) for k in moved
            if element_id in (old_targets.get(k), new_targets.get(k))
        ]
        changes.append(Change(
            change_id=f"change:{kind}:{element_id}", kind=kind, element_id=element_id, element_kind=element_kind,  # type: ignore[arg-type]
            impact="high" if high else "low", fields=fields or [], before=_text(before), after=_text(after), revoked=revoked or [],
            added=added or [], affected_mappings=affected, decision_ids=decided, requires_decision=high, resolved=not high or bool(decided),
        ))

    for element_id in sorted(set(old) | set(new)):
        if element_id not in old:
            kind, element = new[element_id]
            split_from = next((d for d in decisions if d.split and d.split.element_id == element_id), None)
            add("element_added", element_id, kind, False, after=canonical(element), added=[s.at for s in element.provenance.sources])
            if split_from:
                changes[-1] = changes[-1].model_copy(update={"decision_ids": [split_from.decision_id]})
            continue
        kind, element = old[element_id]
        if element_id not in new:
            local = kind == "constraint" and element.level == "local_policy_constraint"
            revoked, _ = support_delta(element, None, renewed)
            entry = entries.get(element_id)
            stale = bool(element.provenance.sources) and all(s.at.input_id in renewed for s in element.provenance.sources)
            if element_id in identity_gone:
                d = identity_gone[element_id]
                add("merged" if d.action == "merge" else "retired", element_id, kind, True, before=canonical(element), after=d.into,
                    revoked=revoked, resolving=(d.action,))
            elif entry is not None and "no_support" in entry.reasons or stale and not local:
                add("support_lost", element_id, kind, True, before=canonical(element), revoked=revoked, resolving=("retire",))
            else:
                # a dependent of a merged or retired element goes with that decision
                cause = sorted({identity_gone[r].decision_id for r in references(kind, element) if r in identity_gone})
                add("element_removed", element_id, kind, not local, before=canonical(element), revoked=revoked, resolving=("retire", "reject"))
                if cause and changes[-1].requires_decision:
                    changes[-1] = Change.model_validate({**changes[-1].model_dump(), "decision_ids": cause, "resolved": True})
            continue
        current = new[element_id][1]
        a, b = canonical(element), canonical(current)
        fields = sorted(k for k in set(a) | set(b) if a.get(k) != b.get(k))
        if "definition" in fields:
            add("definition_changed", element_id, kind, True, fields=["definition"], before=a.get("definition"), after=b.get("definition"), resolving=("redefine",))
        if "aliases" in fields:
            add("aliases_changed", element_id, kind, False, fields=["aliases"], before=a.get("aliases"), after=b.get("aliases"))
        if "level" in fields:
            add("promoted", element_id, kind, True, fields=["level", "justification", "scope"], before=a.get("level"), after=b.get("level"), resolving=("promote",))
        rest = [f for f in fields if f not in ("definition", "aliases", "level", "justification", "scope")]
        if rest and kind == "constraint" and current.level != "ontology_axiom" and set(rest) <= LOCAL_FIELDS:
            add("local_constraint_changed", element_id, kind, False, fields=rest, before={f: a.get(f) for f in rest}, after={f: b.get(f) for f in rest})
        elif rest:
            add("element_modified", element_id, kind, bool(set(rest) & HIGH_FIELDS), fields=rest,
                before={f: a.get(f) for f in rest}, after={f: b.get(f) for f in rest})
        gained, lost = new_members.get(element_id, set()) - old_members.get(element_id, set()), old_members.get(element_id, set()) - new_members.get(element_id, set())
        if gained:
            add("members_added", element_id, kind, False, fields=["members"], after=sorted(gained))
        if lost:
            add("members_removed", element_id, kind, True, fields=["members"], before=sorted(lost), resolving=("split",))
        revoked, added = support_delta(element, current, renewed)
        if revoked or added:
            add("support_changed", element_id, kind, False, revoked=revoked, added=added)
    for d in decisions:
        if d.action == "split" and d.element_id in new:
            add("split", d.element_id, new[d.element_id][0], True, after=d.split.element_id, resolving=("split",))  # type: ignore[union-attr,arg-type]

    # dependencies over both versions; a changed edge or constraint also touches what it relates
    dependents: dict[str, set[str]] = defaultdict(set)
    for index in (old, new):
        for element_id, (kind, element) in index.items():
            for ref in references(kind, element):
                dependents[ref].add(element_id)
    pattern_terms = {p.pattern_id: set(p.term_ids) for p in patterns.patterns}
    for pattern_id, terms in pattern_terms.items():
        for term in terms:
            dependents[term].add(f"pattern:{pattern_id}")
    changed = {c.element_id for c in changes}
    for c in changes:
        kind, element = (new.get(c.element_id) or old.get(c.element_id))  # type: ignore[misc]
        changed |= references(kind, element) if kind in ("hierarchy_edge", "constraint") else set()
    changed |= {d.into for d in decisions if d.into} | {d.split.element_id for d in decisions if d.split}
    affected, todo = set(changed), sorted(changed)
    while todo:
        for dependent in dependents.get(todo.pop(), ()):
            if dependent not in affected:
                affected.add(dependent)
                todo.append(dependent)

    requirements = [
        ValidationRequirement(check="structural", scope="full", reason="cheap; every reference, cycle and mapping target is rechecked"),
        ValidationRequirement(check="support", scope="full", reason="every published element must resolve to an active source or a declared seed"),
        ValidationRequirement(check="changes", scope="full", reason="every high-impact change needs an explicit decision"),
        behavior_requirement(base, decisions, sources),
    ]
    changes.sort(key=lambda c: c.change_id)
    return Changeset(
        base_release=base.ontology.release_id if base else None, base_revision=base.ontology.revision if base else None,
        candidate_revision=candidate.ontology.revision, sources=sources, decisions=[d.decision_id for d in decisions],
        changes=changes, changed_elements=sorted(changed), affected_elements=sorted(a for a in affected if not a.startswith("pattern:")),
        affected_patterns=sorted(a.removeprefix("pattern:") for a in affected if a.startswith("pattern:")),
        dependencies=[Dependency(element_id=i, dependents=sorted(dependents.get(i, ()))) for i in sorted({c.element_id for c in changes})],
        requirements=requirements,
    )


def behavior_requirement(base: Release | None, decisions: list[ReviewDecision], sources: list[InventoryEntry]) -> ValidationRequirement:
    """When affectedness cannot be established the whole probe set is rerun (documented in the README)."""
    if base is None:
        return ValidationRequirement(check="behavior", scope="full", reason="cold start: every probe is compared with its reviewed expected answers")
    if any(d.action in IDENTITY_DECISIONS[:2] for d in decisions):
        return ValidationRequirement(check="behavior", scope="full", reason="a merge or split redirects identities that any probe may name")
    if base.validation is None or base.probes is None:
        return ValidationRequirement(check="behavior", scope="full", reason="the base release has no recorded probe dependencies")
    changed = sorted(s.input_id for s in sources if s.change != "unchanged")
    return ValidationRequirement(
        check="behavior", scope="affected",
        reason="probes that read a changed element, ask about a changed/added/retired source "
               f"({', '.join(changed) or 'none'}) or are new or edited are rerun; the rest are carried forward from the base",
    )
