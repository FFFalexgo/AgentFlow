"""Restricted, deterministic first-order typed anti-unification over structures.

The fragment: terms are constructors, entities, attributes of terms, literals and symbols. Identical terms stay
constants. Where compatible leaves differ they become a typed variable; the same tuple of differing subterms always
reuses the same variable, so shared identity is kept and independent positions stay independent. Constructors that
differ, fixed symbols (modality, polarity, units, qualifiers...), incompatible types and optional parts present in
only some occurrences are never generalized: the unifier fails with the first difference instead of building a wildcard.

Grouping is greedy in a documented order: structures are blocked by a shallow shape key, sorted by (input, record),
and each joins the first cluster it unifies with, else starts a new one. This is deterministic and independent of the
input order. It is not a globally optimal or unique least general generalization; anti-unification of the clusters
found is least general only inside this fragment.
"""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ...schemas.ontology.candidates import Count
from ...schemas.ontology.patterns import (
    Abstention, Attr, Binding, Con, Ent, Lit, Pattern, PatternOccurrence, Sym, Support, Term, Var, Variable,
)

from .structures import Lookup, Structure, sorts_of
from .terms import describe, first_diff, key, substitute


class Failure(Exception):
    def __init__(self, code: str, path: str, message: str) -> None:
        super().__init__(message)
        self.code, self.path, self.message = code, path, message


@dataclass
class VarInfo:
    name: str
    form: str
    sort: str | None
    entity_kind: str | None
    requirement: str | None
    bindings: tuple[Term, ...]


@dataclass
class Unifier:
    """One n-ary anti-unification. The variable table is local to the run, so runs never share state."""

    table: dict[str, VarInfo] = field(default_factory=dict)

    def variable(self, ts: list[Term], form: str, sort: str | None, entity_kind: str | None, requirement: str | None) -> Var:
        text = "\u0000".join(key(t) for t in ts)
        if text not in self.table:
            self.table[text] = VarInfo(f"v{len(self.table) + 1}", form, sort, entity_kind, requirement, tuple(ts))
        return Var(name=self.table[text].name)

    def run(self, ts: list[Term], path: str) -> Term:
        if len({key(t) for t in ts}) == 1:
            return ts[0]
        nodes = {t.node for t in ts}
        if len(nodes) > 1:
            raise Failure("incompatible_structure", path, " versus ".join(sorted({describe(t) for t in ts})))
        first = ts[0]
        if isinstance(first, Con):
            heads = {(t.head, len(t.args)) for t in ts if isinstance(t, Con)}  # type: ignore[union-attr]
            if len(heads) > 1:
                raise Failure("incompatible_structure", f"{path}/{first.head}", "constructors differ: " + " versus ".join(f"{h}/{n}" for h, n in sorted(heads)))
            return Con(
                head=first.head, label=first.label,
                args=[self.run([t.args[i] for t in ts], f"{path}/{first.head}") for i in range(len(first.args))],  # type: ignore[union-attr]
            )
        if isinstance(first, Attr):
            names = {t.attribute for t in ts}  # type: ignore[union-attr]
            if len(names) > 1:
                raise Failure("incompatible_structure", f"{path}/attribute", "attributes differ: " + " versus ".join(sorted(names)))
            return Attr(owner=self.run([t.owner for t in ts], f"{path}/{first.attribute}"), attribute=first.attribute)  # type: ignore[union-attr]
        if isinstance(first, Sym):
            roles = {t.role for t in ts}  # type: ignore[union-attr]
            if len(roles) > 1:
                raise Failure("incompatible_structure", path, "symbol roles differ: " + " versus ".join(sorted(roles)))
            if first.fixed:
                raise Failure("fixed_mismatch", f"{path}/{first.role}", f"{first.role}: " + " versus ".join(sorted({t.value for t in ts})))  # type: ignore[union-attr]
            return self.variable(ts, "symbol", f"symbol:{first.role}", None, None)
        if isinstance(first, Lit):
            values = [t.value for t in ts]  # type: ignore[union-attr]
            if len({v.kind for v in values}) > 1:
                raise Failure("incompatible_sort", path, "literal kinds differ: " + " versus ".join(sorted({v.kind for v in values})))
            if len({v.unit for v in values}) > 1:
                raise Failure("incompatible_unit", path, "units differ: " + " versus ".join(sorted({str(v.unit) for v in values})))
            unit = f":{values[0].unit}" if values[0].unit else ""
            return self.variable(ts, "literal", f"literal:{values[0].kind}{unit}", None, None)
        if isinstance(first, Ent):
            ents = [t for t in ts if isinstance(t, Ent)]
            if len({e.entity_kind for e in ents}) > 1:
                raise Failure("incompatible_sort", path, "entity kinds differ: " + " versus ".join(sorted({e.entity_kind for e in ents})))
            known = sorted({e.sort for e in ents if e.sort})
            if len(known) > 1:
                raise Failure("incompatible_sort", path, "no common type: " + " versus ".join(known))
            missing = sum(e.sort is None for e in ents)
            requirement = None
            if missing:
                requirement = (
                    f"no supported type for {missing} of {len(ents)} bindings" + (f"; only {known[0]} is known" if known else "")
                )
            return self.variable(ts, "entity", known[0] if known else None, first.entity_kind, requirement)
        raise Failure("incompatible_structure", path, f"{describe(first)} cannot be generalized")


@dataclass
class Cluster:
    members: list[Structure]
    body: Term | None = None
    unifier: Unifier | None = None


def try_join(members: list[Structure], candidate: Structure) -> tuple[Term, Unifier]:
    for m in members:
        if m.alternation and candidate.alternation and m.alternation != candidate.alternation:
            raise Failure(
                "alternation_mismatch", "guard.bundles",
                f"alternatives are {m.alternation} in {m.at.record_id} but {candidate.alternation} in {candidate.at.record_id}",
            )
    unifier = Unifier()
    body = unifier.run([m.term for m in [*members, candidate]], "")
    return body, unifier


def generalize_block(structures: list[Structure]) -> tuple[list[Cluster], list[Abstention]]:
    """Cluster one block. Pure: the result depends only on the structures, in sorted order."""
    clusters: list[Cluster] = []
    abstentions: list[Abstention] = []
    for s in sorted(structures, key=lambda s: (s.at.input_id, s.at.record_id)):
        failure: Failure | None = None
        against: Structure | None = None
        for cluster in clusters:
            try:
                cluster.body, cluster.unifier = try_join(cluster.members, s)
            except Failure as error:
                if failure is None:
                    failure, against = error, cluster.members[0]
                continue
            cluster.members.append(s)
            break
        else:
            if failure is not None and against is not None:
                abstentions.append(Abstention(
                    abstention_id=f"{failure.code}:{s.at.input_id}:{s.at.record_id}", code=failure.code,  # type: ignore[arg-type]
                    kind=s.kind, at=s.at, against=against.at, path=failure.path or None, message=failure.message,
                ))
            clusters.append(Cluster([s]))
    return clusters, abstentions


def to_pattern(cluster: Cluster, lookup: Lookup, number: int) -> Pattern:
    members = cluster.members
    assert cluster.body is not None and cluster.unifier is not None
    infos = sorted(cluster.unifier.table.values(), key=lambda i: int(i.name[1:]))
    variables = [
        Variable(name=i.name, form=i.form, sort=i.sort, entity_kind=i.entity_kind, requirement=i.requirement)  # type: ignore[arg-type]
        for i in infos
    ]
    return finish_pattern(cluster.body, variables, members, lambda m, index: [Binding(variable=i.name, term=i.bindings[index]) for i in infos], lookup, number, True)


def single_pattern(structure: Structure, lookup: Lookup, number: int) -> Pattern:
    return finish_pattern(structure.term, [], [structure], lambda m, index: [], lookup, number, False)


def finish_pattern(body: Term, variables: list[Variable], members: list[Structure], bindings, lookup: Lookup, number: int, generalized: bool) -> Pattern:
    head = body.head if isinstance(body, Con) else key(body)
    per_doc = Counter(m.at.input_id for m in members)
    relied = {m.term_id for m in members if m.term_id} | {s for m in members for s in m.sorts} | {v.sort for v in variables if v.sort}
    terms = sorted(t for t in relied if t in lookup.known_terms)
    reasons = []
    if any(v.requirement for v in variables):
        reasons.append("untyped_variable")
    if any(t in lookup.review_terms for t in terms):
        reasons.append("term_needs_review")
    return Pattern(
        pattern_id=f"pattern:{head}#{number}", kind=members[0].kind, head=head, generalized=generalized, body=body,
        variables=variables,
        occurrences=[
            PatternOccurrence(
                at=m.at, owner_kind=m.owner_kind, original=m.term, substitution=bindings(m, index),  # type: ignore[arg-type]
                guard=m.guard, evidence=m.evidence, term_id=m.term_id,
            )
            for index, m in enumerate(members)
        ],
        support=Support(
            occurrences=len(members), documents=len(per_doc),
            per_document=[Count(label=k, count=v) for k, v in sorted(per_doc.items())],
        ),
        review="needs_review" if reasons else "auto", review_reasons=reasons, term_ids=terms,
    )


def round_trip(pattern: Pattern, fresh: dict[tuple[str, str], Structure]) -> tuple[str, str] | None:
    """(path, message) of the first difference between an occurrence restored from the pattern and its source, or None."""
    for occurrence in pattern.occurrences:
        source = fresh.get((occurrence.at.input_id, occurrence.at.record_id))
        if source is None:
            return "/", f"{occurrence.at.record_id} is not in the extraction"
        try:
            applied = substitute(pattern.body, {b.variable: b.term for b in occurrence.substitution})
        except KeyError as error:
            return "/", str(error)
        if diff := first_diff(applied, source.term):
            return diff
        if key(occurrence.original) != key(source.term):
            return "/", "the stored original differs from the source structure"
        if occurrence.guard != source.guard:
            return "guard", "the retained guard differs from the source guard"
    return None


def generalize(structures: list[Structure], lookup: Lookup, fresh: dict[tuple[str, str], Structure], *,
               enabled: bool = True, workers: int = 1) -> tuple[list[Pattern], list[Abstention]]:
    """Patterns and abstentions for all structures. `workers` only changes speed: results are reduced in block order."""
    blocks: dict[str, list[Structure]] = {}
    for s in structures:
        blocks.setdefault(s.block, []).append(s)
    ordered = sorted(blocks.items())
    counters: Counter[str] = Counter()
    patterns: list[Pattern] = []
    abstentions: list[Abstention] = []

    def next_number(head: str) -> int:
        counters[head] += 1
        return counters[head]

    if not enabled:
        for _, block in ordered:
            for s in sorted(block, key=lambda s: (s.at.input_id, s.at.record_id)):
                patterns.append(single_pattern(s, lookup, next_number(s.term.head)))  # type: ignore[union-attr]
        return sorted(patterns, key=lambda p: p.pattern_id), abstentions
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            results = list(pool.map(lambda item: generalize_block(item[1]), ordered))
    else:
        results = [generalize_block(block) for _, block in ordered]
    for clusters, found in results:
        abstentions += found
        for cluster in clusters:
            if len(cluster.members) == 1:
                s = cluster.members[0]
                abstentions.append(Abstention(
                    abstention_id=f"one_off:{s.at.input_id}:{s.at.record_id}", code="one_off", kind=s.kind, at=s.at,
                    message="no other structure of its shape unifies with it, so there is nothing to generalize",
                ))
                continue
            pattern = to_pattern(cluster, lookup, next_number(cluster.members[0].term.head))  # type: ignore[union-attr]
            if failed := round_trip(pattern, fresh):
                path, message = failed
                for member in cluster.members:
                    abstentions.append(Abstention(
                        abstention_id=f"round_trip_failed:{member.at.input_id}:{member.at.record_id}", code="round_trip_failed",
                        kind=member.kind, at=member.at, path=path, message=message,
                    ))
                continue
            patterns.append(pattern)
    return sorted(patterns, key=lambda p: p.pattern_id), sorted(abstentions, key=lambda a: a.abstention_id)
