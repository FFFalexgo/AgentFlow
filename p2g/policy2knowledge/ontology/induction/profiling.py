"""Deterministic profiling: validated extraction results -> evidence-backed candidate profiles.

Nothing here calls a model or reads anything but the extraction results it is given. Each input is profiled
into a shared collector; the collector's output is sorted, so the input order never shows in the result.
"""

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
import json
import re
from typing import Any

from ...kg_extraction.validation.graph import governing_context
from ...schemas.kg_extraction.condition import condition_ids
from ...schemas.kg_extraction.entity import AttributeRef, Entity, Operand, TypedValue
from ...schemas.kg_extraction.manifest import RunManifest
from ...schemas.kg_extraction.result import Result
from ...schemas.kg_extraction.rule import is_inferred
from ...schemas.common.source import Evidence

from ...schemas.ontology.build import Finding, InputProfile, RunIdentity, SourceIdentity
from ...schemas.ontology.candidates import (
    ArgumentSignature, BundleMembership, Candidate, Context, Count, EntityUse, EventObservation, EventParticipant,
    EventTypeCandidate, Gate, PropertyCandidate, PropertyObservation, RelationCandidate, RelationObservation,
    RelationSignature, RoleCandidate, RoleObservation, RoleSignature, Stats, TermRef, TypeCandidate,
    TypeObservation, ValueCandidate, ValueObservation,
)
from ...schemas.ontology.common import EvidenceRef, EvidenceStatus, InputId, OccurrenceRef
from .index import GraphIndex, build_index, expression_literals

# Edges that are uses of an entity; each becomes an EntityUse of kind `type.lower()`.
USE_EDGES = {
    "CLAIM_SUBJECT", "CLAIM_OBJECT", "PARTICIPANT", "CONDITION_SUBJECT", "CONDITION_VALUE", "CALCULATION_INPUT",
    "CALCULATION_OUTPUT", "SCOPE_ENTITY",
}


class InsufficientInput(ValueError):
    """The extraction cannot support induction: it lacks the 2.5 semantic records, or the inputs are ambiguous."""


@dataclass
class LoadedInput:
    input_id: str
    path: str
    result: Result
    manifest: RunManifest
    files_read: list[str]


def norm(text: str) -> str:
    return "_".join(text.casefold().split())


def value_text(value: TypedValue) -> str:
    raw = value.value
    if isinstance(raw, bool):
        return str(raw).lower()
    if isinstance(raw, (int, float)):
        return format(Decimal(str(raw)).normalize(), "f")
    return norm(str(raw))


def counts(counter: Counter[str]) -> list[Count]:
    return [Count(label=label, count=n) for label, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]


@dataclass
class Draft:
    extra: dict[str, Any] = field(default_factory=dict)
    surfaces: Counter[str] = field(default_factory=Counter)
    aliases: Counter[str] = field(default_factory=Counter)
    observations: list[Any] = field(default_factory=list)


class Collector:
    def __init__(self) -> None:
        self.drafts: dict[tuple[str, str], Draft] = {}
        self.findings: list[Finding] = []

    def draft(self, kind: str, key: str, surface: str, **extra: Any) -> Draft:
        draft = self.drafts.setdefault((kind, key), Draft(extra))
        draft.surfaces[surface] += 1
        return draft


def _sort_key(observation: Any) -> tuple[str, str, str, str]:
    return observation.at.input_id, observation.at.record_id, observation.at.path or "", observation.model_dump_json()


def _stats(observations: list[Any]) -> Stats:
    lines: dict[tuple[str, int], str | None] = {}
    for observation in observations:
        for evidence in observation.evidence:
            lines.setdefault((observation.at.input_id, evidence.line), evidence.line_text)
    texts = Counter(norm(t) for t in lines.values() if t is not None)
    return Stats(
        occurrences=len(observations), promotable_occurrences=sum(o.promotable for o in observations),
        documents=len({o.at.input_id for o in observations}), statements=len(lines),
        repeated_statements=sum(n - 1 for n in texts.values()),
    )


def _argument(term: TermRef | None) -> ArgumentSignature:
    if term is None:
        return ArgumentSignature(form="none")
    return ArgumentSignature(
        form=term.form, entity_kind=term.entity_kind, type_keys=term.type_keys,
        literal_kind=term.literal.kind if term.literal else None,
    )


def finish(collector: Collector) -> list[Candidate]:
    """Turn drafts into sorted candidates and derive the aggregates that need every observation."""
    units_by_type: dict[str, Counter[str]] = {}
    built: list[Candidate] = []
    for (kind, key), draft in sorted(collector.drafts.items()):
        observations = sorted(draft.observations, key=_sort_key)
        surfaces = counts(draft.surfaces)
        common: dict[str, Any] = {
            "candidate_id": f"{kind}:{key}", "key": key, "label": surfaces[0].label, "surface_forms": surfaces,
            "stats": _stats(observations), "observations": observations,
        }
        if kind in ("type", "role"):
            common["aliases"] = counts(draft.aliases)
        if kind == "type":
            tally = {name: Counter() for name in ("out", "in", "roles", "attrs")}
            for observation in observations:
                for use in observation.uses:
                    if use.kind == "claim_subject" and use.label:
                        tally["out"][use.label] += 1
                    if use.kind == "claim_object" and use.label:
                        tally["in"][use.label] += 1
                    if use.kind == "participant" and use.label:
                        tally["roles"][use.label] += 1
                    if use.attribute:
                        tally["attrs"][use.attribute] += 1
            built.append(TypeCandidate(
                kind="type", type_hints=counts(draft.extra["hints"]),
                outgoing_predicates=counts(tally["out"]), incoming_predicates=counts(tally["in"]),
                participant_roles=counts(tally["roles"]), attributes=counts(tally["attrs"]), **common,
            ))
        elif kind == "role":
            built.append(RoleCandidate(kind="role", qualifies=counts(draft.extra["hints"]), **common))
        elif kind == "property":
            units = Counter(
                u for o in observations
                for u in (o.unit, o.counterpart.literal.unit if o.counterpart and o.counterpart.literal else None) if u
            )
            owner = draft.extra["owner_type"]
            if owner is not None:
                units_by_type.setdefault(owner, Counter()).update(units)
            built.append(PropertyCandidate(
                kind="property", owner_type=owner, attribute=draft.extra["attribute"],
                uses=counts(Counter(o.use for o in observations)), units=counts(units), **common,
            ))
        elif kind == "relation":
            signatures = Counter(
                json.dumps([_argument(o.subject).model_dump(mode="json"), _argument(o.object).model_dump(mode="json")])
                for o in observations
            )
            built.append(RelationCandidate(
                kind="relation", source_wordings=counts(draft.extra["wordings"]),
                signatures=[
                    RelationSignature(subject=json.loads(s)[0], object=json.loads(s)[1], count=n)
                    for s, n in sorted(signatures.items())
                ], **common,
            ))
        elif kind == "event_type":
            roles: dict[str, tuple[int, Counter[str]]] = {}
            for observation in observations:
                for participant in observation.participants:
                    n, types = roles.get(participant.role, (0, Counter()))
                    types.update(participant.target.type_keys or [participant.target.form])
                    roles[participant.role] = (n + 1, types)
            built.append(EventTypeCandidate(
                kind="event_type", source_wordings=counts(draft.extra["wordings"]),
                modalities=counts(Counter(o.action.modality for o in observations)),
                roles=[RoleSignature(role=r, count=n, type_keys=counts(t)) for r, (n, t) in sorted(roles.items())], **common,
            ))
        else:
            built.append(ValueCandidate(
                kind="value", value_kind=draft.extra["value_kind"], value=draft.extra["value"], unit=draft.extra["unit"],
                **common,
            ))
    for candidate in built:
        if isinstance(candidate, TypeCandidate) and candidate.key in units_by_type:
            candidate.units = counts(units_by_type[candidate.key])
    return built


class InputProfiler:
    """Profiles one input into the shared collector."""

    def __init__(self, loaded: LoadedInput, collector: Collector) -> None:
        self.input_id: InputId = loaded.input_id
        self.loaded = loaded
        self.result = loaded.result
        self.collector = collector
        self.index: GraphIndex = build_index(loaded.result)
        self.entities = {e.entity_id: e for e in loaded.result.entities}
        self.scopes = {s.scope_id: s for s in loaded.result.scopes}
        self.conditions = {c.condition_id: c for c in loaded.result.conditions}
        self.rules = {r.rule_id: r for r in loaded.result.rules}
        self.bundles = {b.bundle_id: b for b in loaded.result.bundles}
        self.membership: dict[str, list[BundleMembership]] = {}
        for bundle in loaded.result.bundles:
            for role, ids in (("member", bundle.members), ("target", bundle.targets)):
                for member in ids:
                    self.membership.setdefault(member, []).append(BundleMembership(
                        bundle=bundle.bundle_id, kind=bundle.kind, operator=bundle.operator, role=role, count=bundle.count,
                    ))
        cited = {i for issue in loaded.result.issues if issue.kind != "uncovered" for i in issue.item_ids}
        self.unresolved = {
            claim_id for claim_id, (claim, _) in self.index.claims.items() if claim.condition_status == "unresolved"
        }
        self.unresolved_cited = self.unresolved & cited
        self._warned: set[tuple[str, int, str | None]] = set()
        self._unrepresented: set[str] = set()
        self._contexts: dict[tuple[str, str], Context] = {}

    # --- references and evidence -------------------------------------------------------------------------

    def ref(self, record_id: str, path: str | None = None) -> OccurrenceRef:
        return OccurrenceRef(input_id=self.input_id, record_id=record_id, path=path)

    def finding(self, code: str, severity: str, message: str, record: str | None = None) -> None:
        self.collector.findings.append(Finding(
            code=code, severity=severity, input_id=self.input_id, at=self.ref(record) if record else None, message=message,
        ))

    def evidence(self, evidence: Evidence, owner: str) -> EvidenceRef:
        text = self.index.line_text.get(evidence.line)
        status: EvidenceStatus
        if evidence.span is not None:
            status = "exact"
        elif not evidence.unresolved:
            status = "line_only"
        elif text is None or not evidence.mention:
            status = "unverified"
        else:
            found = len(re.findall(re.escape(evidence.mention), text, re.IGNORECASE))
            status = "ambiguous_span" if found > 1 else "mention_not_found" if found == 0 else "unverified"
        mark = (owner, evidence.line, evidence.mention)
        if status in ("ambiguous_span", "mention_not_found", "unverified") and mark not in self._warned:
            self._warned.add(mark)
            self.finding(
                f"evidence_{status}", "info" if status == "unverified" else "warning",
                f"line {evidence.line}: mention {evidence.mention!r} is {status.replace('_', ' ')}; the line itself is cited",
                owner,
            )
        return EvidenceRef(
            line=evidence.line, status=status, mention=evidence.mention, span=evidence.span, line_text=text,
            heading=evidence.heading, unit_id=evidence.unit_id, row=evidence.row, column=evidence.column, item=evidence.item,
        )

    def lines(self, original_line: dict[str, str]) -> list[EvidenceRef]:
        return [
            EvidenceRef(line=int(n), status="line_only", line_text=t)
            for n, t in sorted(original_line.items(), key=lambda kv: int(kv[0]))
        ]

    def owner_evidence(self, kind: str, owner: str) -> list[EvidenceRef]:
        if kind == "rule":
            return self.lines(self.rules[owner].original_line)
        records = {
            "claim": lambda: self.index.claims[owner][0], "calculation": lambda: self.index.calculations[owner][0],
            "bundle": lambda: self.bundles[owner],
        }
        return [self.evidence(e, owner) for e in records[kind]().evidence]

    # --- terms and contexts ------------------------------------------------------------------------------

    def type_keys(self, entity: Entity) -> list[str]:
        if entity.kind == "type_reference":
            return [norm(entity.label)]
        if entity.type_hint:
            return [norm(entity.type_hint)]
        if entity.kind == "variable":
            return sorted({k for target in entity.ranges_over for k in self.type_keys(self.entities[target])})
        return []

    def term(self, operand: Operand) -> TermRef:
        if isinstance(operand, TypedValue):
            return TermRef(form="literal", literal=operand)
        entity_id, attribute = (operand.entity_id, operand.attribute) if isinstance(operand, AttributeRef) else (operand, None)
        entity = self.entities[entity_id]
        return TermRef(
            form="attribute" if attribute else "entity", entity=self.ref(entity_id), entity_kind=entity.kind,
            label=entity.label, type_keys=self.type_keys(entity), attribute=attribute,
        )

    def scope_chain(self, scope_id: str | None) -> list[str]:
        chain: list[str] = []
        while scope_id is not None and scope_id not in chain:
            chain.append(scope_id)
            scope_id = self.scopes[scope_id].parent_id
        return chain

    def context(self, kind: str, owner: str) -> Context:
        if (kind, owner) not in self._contexts:
            self._contexts[kind, owner] = self._context(kind, owner)
        return self._contexts[kind, owner]

    def _context(self, kind: str, owner: str) -> Context:
        bundles = sorted(self.membership.get(owner, []), key=lambda m: (m.bundle, m.role))
        if kind == "rule":
            rule = self.rules[owner]
            gc = governing_context(self.result, owner)
            return Context(
                owner=self.ref(owner), owner_kind="rule", scope_ids=gc["scopes"],
                condition_ids=condition_ids(rule.condition), branch=rule.branch or ("yes" if rule.condition else None),
                gates=[Gate(condition=c, branch=b, relation=r) for c, b, r in gc["gates"]], bundles=bundles,
            )
        status = None
        if kind == "claim":
            claim = self.index.claims[owner][0]
            scope, tree, status = claim.scope_id, claim.condition, claim.condition_status
        elif kind == "calculation":
            scope, tree = (c := self.index.calculations[owner][0]).scope_id, c.condition
        elif kind == "bundle":
            scope, tree = self.bundles[owner].scope_id, None
        else:
            scope, tree = self.entities[owner].scope_id, None
        return Context(
            owner=self.ref(owner), owner_kind=kind, scope_ids=self.scope_chain(scope),
            condition_ids=condition_ids(tree), condition_status=status, bundles=bundles,
        )

    def common(self, owner_kind: str, owner: str, path: str | None, evidence: list[EvidenceRef]) -> dict[str, Any]:
        excluded = owner_kind == "claim" and owner in self.unresolved
        return {
            "at": self.ref(owner, path), "context": self.context(owner_kind, owner), "evidence": evidence,
            "promotable": not excluded, "exclusion": "unresolved_claim" if excluded else None,
        }

    # --- observations ------------------------------------------------------------------------------------

    def entity_uses(self, entity_id: str) -> list[EntityUse]:
        return [
            EntityUse(kind=e.type.lower(), at=self.ref(e.src, e.path), label=e.label, attribute=e.attribute)
            for e in self.index.reverse.get(entity_id, ()) if e.type in USE_EDGES
        ]

    def attribute(self, operand: Operand, use: str, owner_kind: str, owner: str, path: str,
                  evidence: list[EvidenceRef], **fields: Any) -> None:
        """A property observation; an operand that is not an entity attribute carries no property."""
        if not isinstance(operand, AttributeRef):
            return
        term = self.term(operand)
        owner_type = term.type_keys[0] if len(term.type_keys) == 1 else None
        draft = self.collector.draft(
            "property", f"{owner_type or '_'}.{norm(operand.attribute)}", operand.attribute,
            owner_type=owner_type, attribute=operand.attribute,
        )
        draft.observations.append(PropertyObservation(
            **self.common(owner_kind, owner, path, evidence), use=use, attribute=term, **fields,
        ))

    def value(self, literal: TypedValue, use: str, owner_kind: str, owner: str, path: str,
              evidence: list[EvidenceRef], used_with: Operand | None, operator: str | None) -> None:
        members = [TypedValue(kind="enumeration", value=v) for v in literal.values] if literal.values else [literal]
        for member in members:
            text = value_text(member)
            draft = self.collector.draft(
                "value", f"{member.kind}:{text}" + (f":{member.unit}" if member.unit else ""), str(member.value),
                value_kind=member.kind, value=text, unit=member.unit,
            )
            draft.observations.append(ValueObservation(
                **self.common(owner_kind, owner, path, evidence), use=use, value=member,
                used_with=self.term(used_with) if used_with is not None else None, operator=operator,
            ))

    def profile(self) -> InputProfile:
        self.entities_pass()
        self.conditions_pass()
        self.rules_pass()
        self.information_pass()
        return self.summary()

    def entities_pass(self) -> None:
        for entity in sorted(self.result.entities, key=lambda e: e.entity_id):
            evidence = [self.evidence(e, entity.entity_id) for e in entity.evidence]
            uses = self.entity_uses(entity.entity_id)
            common = self.common("entity", entity.entity_id, None, evidence)
            term, hint = self.term(entity.entity_id), entity.type_hint
            if entity.kind == "role":
                draft = self.collector.draft("role", norm(entity.label), entity.label, hints=Counter())
                draft.aliases.update(entity.aliases)
                draft.extra["hints"].update([hint] if hint else [])
                draft.observations.append(RoleObservation(**common, via="declaration", role=term))
            elif entity.kind == "type_reference":
                draft = self.collector.draft("type", norm(entity.label), entity.label, hints=Counter())
                draft.aliases.update(entity.aliases)
                draft.extra["hints"].update([hint] if hint else [])
                draft.observations.append(TypeObservation(
                    **common, via="declaration", entity=term, type_hint=hint, uses=uses,
                ))
            # A hint names the type an entity falls under. A type reference or role keeps its uses on its own
            # declaration; an instance or variable carries them to each type it is observed under.
            carries = uses if entity.kind in ("instance", "variable") else []
            for key in ([norm(hint)] if hint else self.type_keys(entity) if entity.kind == "variable" else []):
                draft = self.collector.draft("type", key, hint or key, hints=Counter())
                draft.observations.append(TypeObservation(
                    **common, via="type_hint", entity=term, type_hint=hint, uses=carries,
                ))
            if entity.kind in ("instance", "variable") and not self.type_keys(entity):
                self.finding(
                    "entity_untyped", "info", f"{entity.kind} {entity.label!r} has no type the source supports",
                    entity.entity_id,
                )
            if not uses:
                self.finding("entity_unused", "info", f"{entity.label!r} is not referenced by any record", entity.entity_id)

    def conditions_pass(self) -> None:
        used = {use.condition_id for use in self.index.condition_uses}
        for condition_id in sorted(set(self.conditions) - used):
            self.finding("condition_unused", "info", "no rule, claim, calculation or bundle uses this condition", condition_id)
        for use in self.index.condition_uses:
            condition = self.conditions[use.condition_id]
            subject, compared = condition.subject_ref, condition.value_ref or condition.typed_value
            if subject is None and compared is None:
                if condition.condition_id not in self._unrepresented:
                    self._unrepresented.add(condition.condition_id)
                    self.finding(
                        "condition_unrepresented", "info",
                        f"{condition.condition_id} ({condition.subject!r}) has no typed references", condition.condition_id,
                    )
                continue
            evidence = (
                [self.evidence(e, condition.condition_id) for e in condition.evidence]
                or self.owner_evidence(use.owner_kind, use.owner_id)
            )
            fields = {
                "operator": condition.operator, "quantifier": condition.quantifier, "period": condition.period,
                "negated": use.negated,
            }
            where = (use.owner_kind, use.owner_id, use.path, evidence)
            if subject is not None:
                self.attribute(
                    subject, "condition_read", *where,
                    counterpart=self.term(compared) if compared is not None else None, **fields,
                )
            if isinstance(condition.value_ref, AttributeRef):
                self.attribute(
                    condition.value_ref, "condition_compared", *where,
                    counterpart=self.term(subject) if subject is not None else None, **fields,
                )
            if condition.typed_value is not None:
                self.value(condition.typed_value, "condition_value", *where, subject, condition.operator)

    def rules_pass(self) -> None:
        for rule in sorted(self.result.rules, key=lambda r: r.rule_id):
            if is_inferred(rule.rule_id):
                self.finding("inferred_rule_excluded", "info", "inferred do-nothing rule is not semantic evidence", rule.rule_id)
                continue
            if rule.event is None:
                self.finding("rule_without_event", "info", "rule has no event; its action text is not profiled", rule.rule_id)
                continue
            event = rule.event
            evidence = self.lines(rule.original_line)
            participants = [
                EventParticipant(
                    role=p.role, target=self.term(p.target), qualifiers=p.qualifiers,
                    evidence=self.evidence(p.evidence, rule.rule_id) if p.evidence else None,
                )
                for p in event.participants
            ]
            draft = self.collector.draft("event_type", norm(event.predicate), event.predicate, wordings=Counter())
            draft.extra["wordings"].update([event.source_text] if event.source_text else [])
            draft.observations.append(EventObservation(
                **self.common("rule", rule.rule_id, "event", evidence), action=rule.action, negated=event.negated,
                temporal=event.temporal, source_text=event.source_text, participants=participants,
            ))
            for position, participant in enumerate(event.participants):
                path, target = f"event.participants[{position}]", participant.target
                if isinstance(target, TypedValue):
                    self.value(target, "participant", "rule", rule.rule_id, path, evidence, None, None)
                    continue
                self.attribute(
                    target, "action_output" if participant.role == "output" else "action_input", "rule", rule.rule_id,
                    path, evidence,
                )
                entity = self.entities[target.entity_id if isinstance(target, AttributeRef) else target]
                if entity.kind == "role":
                    draft = self.collector.draft("role", norm(entity.label), entity.label, hints=Counter())
                    draft.observations.append(RoleObservation(
                        **self.common("rule", rule.rule_id, path, evidence), via="played", role=self.term(entity.entity_id),
                        participant_role=participant.role, predicate=event.predicate,
                        players=[self.term(p.target) for q, p in enumerate(event.participants) if q != position],
                    ))

    def information_pass(self) -> None:
        linked = {end for e in self.index.edges if e.type == "INFORMS" for end in (e.src, e.dst)}
        for info in sorted(self.result.information, key=lambda i: i.information_id):
            if info.information_id not in linked:
                self.finding(
                    "orphan_information", "info", f"{info.kind} information is not linked to any rule or information",
                    info.information_id,
                )
            if not info.claims and not info.calculations:
                self.finding(
                    "information_without_semantics", "warning" if info.kind == "definition" else "info",
                    f"{info.kind} information has no claims or calculations; its text is not profiled", info.information_id,
                )
        for claim_id in sorted(self.index.claims):
            self.claim(claim_id, self.index.claims[claim_id][0])
        for calculation_id in sorted(self.index.calculations):
            self.calculation(calculation_id, self.index.calculations[calculation_id][0])

    def claim(self, claim_id: str, claim: Any) -> None:
        evidence = [self.evidence(e, claim_id) for e in claim.evidence]
        if claim_id in self.unresolved:
            matched = claim_id in self.unresolved_cited
            self.finding(
                "unresolved_claim" if matched else "unresolved_claim_without_issue", "warning" if matched else "error",
                "condition is unresolved; excluded from automatic promotion" + ("" if matched else " and no issue lists it"),
                claim_id,
            )
        draft = self.collector.draft("relation", norm(claim.predicate), claim.predicate, wordings=Counter())
        draft.extra["wordings"].update([claim.source_predicate] if claim.source_predicate else [])
        draft.observations.append(RelationObservation(
            **self.common("claim", claim_id, None, evidence), subject=self.term(claim.subject),
            object=self.term(claim.object) if claim.object is not None else None, claim_type=claim.claim_type,
            source_predicate=claim.source_predicate, period=claim.period,
        ))
        for side, operand, other in (("subject", claim.subject, claim.object), ("object", claim.object, claim.subject)):
            if isinstance(operand, TypedValue):
                self.value(operand, f"claim_{side}", "claim", claim_id, side, evidence, other, claim.predicate)
            elif operand is not None:
                self.attribute(
                    operand, f"claim_{side}", "claim", claim_id, side, evidence,
                    counterpart=self.term(other) if other is not None else None, operator=claim.predicate,
                    period=claim.period,
                )

    def calculation(self, calculation_id: str, calculation: Any) -> None:
        evidence = [self.evidence(e, calculation_id) for e in calculation.evidence]
        operator = calculation.expression.operator if calculation.expression else calculation.outcome
        fields = {"operator": operator, "period": calculation.period, "unit": calculation.unit}
        self.attribute(calculation.output, "calculation_output", "calculation", calculation_id, "output", evidence, **fields)
        for position, ref in enumerate(calculation.inputs):
            self.attribute(
                ref, "calculation_input", "calculation", calculation_id, f"inputs[{position}]", evidence,
                counterpart=self.term(calculation.output), **fields,
            )
        if calculation.expression:
            for literal, path in expression_literals(calculation.expression, "expression"):
                self.value(
                    literal, "expression_operand", "calculation", calculation_id, path, evidence, calculation.output, operator,
                )

    def summary(self) -> InputProfile:
        result, manifest, source = self.result, self.loaded.manifest, self.loaded.manifest.source
        coverage = {
            "rules": len(result.rules), "inferred_rules": sum(is_inferred(r.rule_id) for r in result.rules),
            "rules_with_event": sum(r.event is not None for r in result.rules), "conditions": len(result.conditions),
            "typed_conditions": sum(c.subject_ref is not None for c in result.conditions),
            "information": len(result.information), "claims": len(self.index.claims),
            "unresolved_claims": len(self.unresolved), "calculations": len(self.index.calculations),
            "entities": len(result.entities), "scopes": len(result.scopes), "bundles": len(result.bundles),
            "issues": len(result.issues),
        }
        return InputProfile(
            input_id=self.input_id, schema_version=manifest.schema_version,
            source=SourceIdentity(
                path=source.path, sha256=source.sha256, line_count=source.line_count,
                declared_policy_id=source.declared_policy_id, declared_version=source.declared_version,
            ) if source else None,
            run=RunIdentity(model=manifest.model, code_version=manifest.code_version, started_at=manifest.started_at),
            files_read=sorted(self.loaded.files_read), coverage=coverage, nodes=self.index.node_counts(),
            edges=self.index.edge_counts(),
        )


def require_enriched(loaded: LoadedInput) -> None:
    """Fail with an actionable prerequisite when an input holds no 2.5 semantic records."""
    result, manifest = loaded.result, loaded.manifest
    if manifest.schema_version != "2.5":
        raise InsufficientInput(
            f"{loaded.input_id}: schema_version {manifest.schema_version} has no entities, claims, events or bundles; "
            "re-run rule extraction with schema 2.5 to induce an ontology"
        )
    semantic = (
        len(result.entities) + sum(len(i.claims) + len(i.calculations) for i in result.information)
        + sum(r.event is not None for r in result.rules)
    )
    if semantic == 0:
        raise InsufficientInput(
            f"{loaded.input_id}: the 2.5 result holds no entities, claims, calculations or events; "
            "an empty profile would look like complete coverage, so re-run extraction on this policy"
        )


def profile_inputs(inputs: list[LoadedInput]) -> tuple[list[InputProfile], list[Candidate], list[Finding]]:
    if not inputs:
        raise InsufficientInput("no input given")
    if duplicated := sorted(n for n, c in Counter(i.input_id for i in inputs).items() if c > 1):
        raise InsufficientInput(f"input identities are not unique: {duplicated}")
    collector = Collector()
    profiles: list[InputProfile] = []
    for loaded in sorted(inputs, key=lambda i: i.input_id):
        require_enriched(loaded)
        profiles.append(InputProfiler(loaded, collector).profile())
    candidates = finish(collector)
    if not candidates:
        raise InsufficientInput("the inputs yielded no candidates")
    findings = sorted(collector.findings, key=lambda f: (
        f.input_id, f.code, f.at.record_id if f.at else "", f.message,
    ))
    return profiles, candidates, findings
