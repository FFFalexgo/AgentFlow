"""Conservative constraint discovery.

Two kinds of output, never confused with an ontology axiom:
- observed patterns: for every argument of a draft predicate and every concept observed in it, the support numerator,
  the eligible occurrences (denominator), the missing/unknown ones, independent documents and every counterexample.
  The population is the rule corpus, not borrowers or submitted documents, so even full support stays an observation:
  no universal range, mandatory property, cardinality or disjointness is inferred from it;
- local policy constraints: a threshold or comparison a specific occurrence states (a condition on a property), scoped
  to that occurrence. The KG keeps the rule; the constraint here only points at it.
Ontology axioms come only from a reviewed seed or an explicit definition; this stage induces none from usage.
"""

from collections import defaultdict

from ...schemas.ontology.candidates import EventTypeCandidate, PropertyCandidate, RelationCandidate
from ...schemas.ontology.common import OccurrenceRef
from ...schemas.ontology.ontology import Constraint, ConstraintSupport, PredicateDef, Provenance
from .signatures import endpoint, property_of
from .snapshot import Snapshot, sources

ORDERING = ("greater_than", "greater_than_or_equal", "less_than", "less_than_or_equal")
NUMERIC = ("quantity", "number", "date")


def _key(at: OccurrenceRef) -> tuple[str, str, str]:
    return at.input_id, at.record_id, at.path or ""


def observed_patterns(s: Snapshot, predicates: list[PredicateDef]) -> list[Constraint]:
    out = []
    for predicate in predicates:
        slots: dict[str, list[tuple[OccurrenceRef, object, object]]] = defaultdict(list)
        for c in s.member_candidates(predicate.predicate_id):
            for o in c.observations:
                if not o.promotable:
                    continue
                if isinstance(c, RelationCandidate):
                    pairs = [("subject", o.subject), ("object", o.object)]
                elif isinstance(c, EventTypeCandidate):
                    pairs = [(p.role, p.target) for p in o.participants]
                else:
                    continue
                for name, ref in pairs:
                    slots[name].append((o.at, endpoint(s, ref), o))
        for argument in predicate.arguments:
            rows = slots[argument.name]
            for observed in argument.observed_types:
                target = observed.label
                hits = [r for r in rows if r[1].type_id == target]  # type: ignore[attr-defined]
                missing = [r for r in rows if r[1].form in ("none", "entity", "attribute") and not r[1].type_id]  # type: ignore[attr-defined]
                others = [r for r in rows if r not in hits and r not in missing]
                out.append(Constraint(
                    constraint_id=f"constraint:endpoint:{predicate.predicate_id}:{argument.name}:{target}", level="observed_pattern",
                    kind="endpoint_type", about=predicate.predicate_id, argument=argument.name, target=target,
                    justification="observation", status="proposed", reasons=["observed_only"],
                    support=ConstraintSupport(
                        support=len(hits), eligible=len(rows), missing=len(missing), documents=len({r[0].input_id for r in hits}),
                        counterexamples=list({_key(r[0]): r[0] for r in sorted(others, key=lambda r: _key(r[0]))}.values()),
                    ),
                    provenance=Provenance(basis=["observed_usage"], sources=sources([r[2] for r in hits]), derived_from=[predicate.predicate_id]),
                ))
    return out


def local_constraints(s: Snapshot, in_draft: set[str]) -> list[Constraint]:
    out = []
    for c in s.profiles.candidates:
        if not isinstance(c, PropertyCandidate):
            continue
        prop = s.term_of.get(c.candidate_id)
        if prop not in in_draft:
            continue
        for o in c.observations:
            if not o.promotable or o.use != "condition_read" or o.counterpart is None or o.operator is None:
                continue
            literal = o.counterpart.literal if o.counterpart.form == "literal" else None
            compared = property_of(s, o.counterpart)
            if literal is None and compared is None:
                continue
            threshold = literal is not None and literal.kind in NUMERIC and o.operator in ORDERING
            out.append(Constraint(
                constraint_id=f"constraint:local:{o.at.input_id}:{o.at.record_id}:{o.at.path or '-'}:{prop}",
                level="local_policy_constraint", kind="threshold" if threshold else "comparison", about=prop,  # type: ignore[arg-type]
                operator=o.operator, value=literal, target=compared, negated=o.negated, scope=o.at, justification="local_source",
                status="accepted", reasons=["source_supported"],
                support=ConstraintSupport(support=1, eligible=1, missing=0, documents=1),
                provenance=Provenance(basis=["local_source"], sources=sources([o]), derived_from=[c.candidate_id]),
            ))
    return sorted(out, key=lambda x: x.constraint_id)
