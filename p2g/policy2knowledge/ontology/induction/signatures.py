"""Predicate argument signatures, property datatypes and enumeration candidates, aggregated from promotable observations.

Endpoint types are the Stage 2 terms of the observed entities. An argument's abstraction is the lowest common supertype of
its observed types through *accepted* subclass edges only, so an unverified edge is never the sole support of another
proposal. If that supertype also covers accepted subclasses never observed in the position, it is too broad: the observed
types stay as scoped alternatives and the abstraction is deferred. Observed types are never asserted as a universal range.
Incompatible endpoint combinations stay separate signatures; incompatible datatypes are flagged for review.
"""

from collections import Counter, defaultdict
import json

from ...schemas.ontology.candidates import (
    Count, EventTypeCandidate, PropertyCandidate, RelationCandidate, TermRef, ValueCandidate,
)
from ...schemas.ontology.ontology import (
    ArgumentDef, DatatypeUse, Endpoint, EnumerationCandidate, HierarchyEdge, PredicateDef, PropertyDef, Provenance,
    ReasonCode, SeedRef, Signature, Slot,
)
from .hierarchy import ancestors
from .profiling import norm
from .snapshot import Snapshot, sources

CATEGORICAL = ("enumeration", "string")
# Literal kinds that can describe the same property; anything across families is flagged for review.
FAMILY = {"quantity": "numeric", "number": "numeric", "enumeration": "categorical", "string": "categorical"}


def endpoint(s: Snapshot, ref: TermRef | None) -> Endpoint:
    if ref is None:
        return Endpoint(form="none")
    if ref.form == "literal":
        literal = ref.literal
        return Endpoint(form="literal", datatype=literal.kind, unit=literal.unit)  # type: ignore[union-attr]
    return Endpoint(
        form=ref.form, type_id=s.type_term(ref), entity_kind=ref.entity_kind,
        attribute=norm(ref.attribute) if ref.attribute else None,
    )


def counted(counter: Counter[str]) -> list[Count]:
    return [Count(label=k, count=n) for k, n in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))]


def seed_ref(s: Snapshot, term_id: str) -> SeedRef | None:
    if s.seed and any(t.term_id == term_id for t in s.seed.terms):
        return SeedRef(seed_id=s.seed.seed_id, seed_version=s.seed.seed_version, term_id=term_id)
    return None


def provenance(s: Snapshot, term_id: str, observations: list, extra: list[str] = ()) -> Provenance:  # type: ignore[assignment]
    seed = seed_ref(s, term_id)
    supports = sources(observations)
    basis = (["seed"] if seed else []) + (["source_occurrence"] if supports else [])
    derived = sorted({*s.terms[term_id].members, *s.terms[term_id].decision_ids, *extra}) if term_id in s.terms else sorted(extra)
    return Provenance(basis=basis or ["source_occurrence"], sources=supports, seed=seed, derived_from=derived)  # type: ignore[arg-type]


def abstraction(observed: set[str], up: dict[str, set[str]], down: dict[str, set[str]]) -> tuple[str | None, str, list[ReasonCode]]:
    """(supertype, status, reasons) for the observed concept IDs of one argument."""
    if len(observed) < 2:
        return None, "none", []
    common = set.intersection(*(up.get(t, {t}) for t in observed))
    lowest = sorted(c for c in common if not any(c != o and c in up.get(o, {o}) for o in common))
    if len(lowest) != 1:
        return None, "deferred", ["no_common_supertype"]
    top = lowest[0]
    # subtypes of an observed type add nothing beyond it; only other branches under the supertype make it too broad
    covered = {a for t in observed for a in up.get(t, {t})} | {d for t in observed for d in down.get(t, set())}
    if down.get(top, set()) - covered - {top}:
        return None, "deferred", ["supertype_too_broad"]
    return top, "proposed", []


def descendants(up: dict[str, set[str]]) -> dict[str, set[str]]:
    down: dict[str, set[str]] = defaultdict(set)
    for node, parents in up.items():
        for p in parents:
            if p != node:
                down[p].add(node)
    return down


def predicates(s: Snapshot, edges: list[HierarchyEdge]) -> list[PredicateDef]:
    up = ancestors(edges)
    down = descendants(up)
    pattern_of: dict[str, set[str]] = defaultdict(set)
    for pattern in s.patterns.patterns:
        for o in pattern.occurrences:
            if o.term_id:
                pattern_of[o.term_id].add(pattern.pattern_id)
    out = []
    for term_id, outcome in sorted(s.outcomes.items()):
        term = s.terms.get(term_id)
        if term is None or term.kind not in ("relation", "event_type") or not outcome.in_draft:
            continue
        observations, wordings = [], Counter()
        rows: list[list[Slot]] = []
        for c in s.member_candidates(term_id):
            assert isinstance(c, (RelationCandidate, EventTypeCandidate))
            wordings.update({w.label: w.count for w in c.source_wordings})
            for o in c.observations:
                if not o.promotable:
                    continue
                observations.append(o)
                if isinstance(c, RelationCandidate):
                    rows.append([Slot(argument="subject", endpoint=endpoint(s, o.subject)), Slot(argument="object", endpoint=endpoint(s, o.object))])
                else:
                    rows.append([Slot(argument=p.role, endpoint=endpoint(s, p.target)) for p in o.participants])
        signatures: dict[str, list] = defaultdict(list)
        for row, o in zip(rows, observations):
            signatures[json.dumps([slot.model_dump(mode="json", exclude_none=True) for slot in row], sort_keys=True)].append(o)
        built_signatures = []
        for n, key in enumerate(sorted(signatures)):
            group = signatures[key]
            built_signatures.append(Signature(
                signature_id=f"{term_id}#s{n + 1}", slots=[Slot.model_validate(x) for x in json.loads(key)],
                occurrences=len(group), documents=len({o.at.input_id for o in group}),
            ))
        arguments = []
        for name in dict.fromkeys(slot.argument for row in rows for slot in row):
            types = Counter(sl.endpoint.type_id for row in rows for sl in row if sl.argument == name and sl.endpoint.type_id)
            datatypes = Counter(
                sl.endpoint.datatype + (f":{sl.endpoint.unit}" if sl.endpoint.unit else "")
                for row in rows for sl in row if sl.argument == name and sl.endpoint.datatype
            )
            untyped = any(
                sl.argument == name and sl.endpoint.form in ("entity", "attribute") and not sl.endpoint.type_id for row in rows for sl in row
            )
            top, status, reasons = abstraction(set(types), up, down)
            arguments.append(ArgumentDef(
                name=name, observed_types=counted(types), datatypes=counted(datatypes), abstraction=top,
                abstraction_status=status, abstraction_reasons=sorted({*reasons, *(["untyped_endpoint"] if untyped else [])}),  # type: ignore[arg-type]
            ))
        out.append(PredicateDef(
            predicate_id=term_id, kind="relation" if term.kind == "relation" else "event", label=term.label,
            wordings=counted(wordings), arguments=arguments, signatures=built_signatures,
            patterns=sorted(pattern_of.get(term_id, ())), status=outcome.status, reasons=list(outcome.reasons),
            provenance=provenance(s, term_id, observations),
        ))
    return out


def properties(s: Snapshot) -> list[PropertyDef]:
    out = []
    for term_id, outcome in sorted(s.outcomes.items()):
        term = s.terms.get(term_id)
        if term is None or term.kind != "property" or not outcome.in_draft:
            continue
        members = [c for c in s.member_candidates(term_id) if isinstance(c, PropertyCandidate)]
        observations = [o for c in members for o in c.observations if o.promotable]
        domain = sorted({d for c in members if c.owner_type for d in [s.term_of.get(f"type:{c.owner_type}")] if d})
        datatypes: Counter[tuple[str, str | None]] = Counter()
        for o in observations:
            if o.counterpart is not None and o.counterpart.form == "literal" and o.counterpart.literal:
                datatypes[o.counterpart.literal.kind, o.counterpart.literal.unit] += 1
            elif o.use == "calculation_output" and o.unit:
                datatypes["quantity", o.unit] += 1
        reasons = list(outcome.reasons)
        families = {FAMILY.get(k, k) for k, _ in datatypes}
        if len(families) > 1 or len({u for k, u in datatypes if k == "quantity"}) > 1:
            reasons = sorted({*reasons, "incompatible_datatypes"} - {"source_supported"})
        label = members[0].attribute if members else term.label
        out.append(PropertyDef(
            property_id=term_id, label=term.label, attribute=label, domain=domain,
            datatypes=[DatatypeUse(datatype=k, unit=u, occurrences=n) for (k, u), n in sorted(datatypes.items(), key=lambda kv: (kv[0][0], kv[0][1] or ""))],
            uses=counted(Counter(o.use for o in observations)),
            status="proposed" if "incompatible_datatypes" in reasons else outcome.status, reasons=reasons,  # type: ignore[arg-type]
            provenance=provenance(s, term_id, observations),
        ))
    return out


def property_of(s: Snapshot, ref: TermRef | None) -> str | None:
    """The Stage 2 property term of an attribute operand, keyed like the profile (owner type key and attribute)."""
    if ref is None or ref.form != "attribute" or ref.attribute is None:
        return None
    owner = ref.type_keys[0] if len(ref.type_keys) == 1 else "_"
    return s.term_of.get(f"property:{owner}.{norm(ref.attribute)}")


def enumerations(s: Snapshot, in_draft: set[str]) -> list[EnumerationCandidate]:
    values: dict[str, Counter[str]] = defaultdict(Counter)
    observed: dict[str, list] = defaultdict(list)
    derived: dict[str, set[str]] = defaultdict(set)
    for c in s.profiles.candidates:
        if not isinstance(c, ValueCandidate) or c.value_kind not in CATEGORICAL:
            continue
        for o in c.observations:
            prop = property_of(s, o.used_with)
            if o.promotable and prop in in_draft:
                values[prop][c.value] += 1  # type: ignore[index]
                observed[prop].append(o)  # type: ignore[index]
                derived[prop].add(c.candidate_id)  # type: ignore[index]
    return [
        EnumerationCandidate(
            enumeration_id=f"enumeration:{prop}", property_id=prop, observed_values=counted(values[prop]), closed=False,
            status="proposed", reasons=["open_enumeration", "observed_only"],
            provenance=Provenance(basis=["observed_usage"], sources=sources(observed[prop]), derived_from=sorted(derived[prop])),
        )
        for prop in sorted(values)
    ]
