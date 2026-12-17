"""Deterministic global reconciliation of one frozen set of decisions into a provisional vocabulary.

Equivalence components are formed with union-find over accepted or proposed `equivalent` decisions, then checked
against every other decision and against the seed before anything merges. A contradictory component is isolated:
none of its members merge, the conflict is reported, and each member keeps its own term. Order of arrival never
decides an identity; term IDs derive from seed IDs or the smallest member candidate ID.
"""

from collections import defaultdict

from ...schemas.ontology.alignment import (
    AlignmentFile, Conflict, Decision, ItemRef, Mapping, MappingKind, Proposal, ReviewFile, ReviewItem, SeedFile, SeedInfo,
    TermTarget, VocabularyFile, VocabularyTerm,
)
from ...schemas.ontology.candidates import Candidate
from .retrieval import Unit, ref_key, squash

CONTRADICTING = {"distinct", "narrower", "broader", "role_of"}
NO_AUTO = {"pending_review", "conflict", "unsupported"}


def vocabulary_version(seed: SeedFile | None) -> str:
    return f"provisional:{seed.seed_id}@{seed.seed_version}" if seed else "provisional:cold-start"


class _Sets:
    def __init__(self, keys: list[tuple[str, str]]):
        self.parent = {k: k for k in keys}

    def find(self, k: tuple[str, str]) -> tuple[str, str]:
        while self.parent[k] != k:
            self.parent[k] = self.parent[self.parent[k]]
            k = self.parent[k]
        return k

    def union(self, a: tuple[str, str], b: tuple[str, str]) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def mapping_kind(candidate: Candidate, observation: object) -> MappingKind:
    match candidate.kind:
        case "type":
            entity = observation.entity  # type: ignore[attr-defined]
            if observation.via == "type_hint" and entity.entity_kind in ("instance", "variable"):  # type: ignore[attr-defined]
                return "membership"
            return "type_reference"
        case "role":
            return "role_use"
        case "property":
            return "property_reference"
        case "relation":
            return "relationship_use"
        case _:
            return "event_use"


def reconcile(
    units: list[Unit], decisions: list[Decision], seed: SeedFile | None,
) -> tuple[VocabularyFile, AlignmentFile, ReviewFile]:
    version = vocabulary_version(seed)
    # An induced ID is `term:<smallest member>`. A seed may reuse such an ID (a release fed back as the base of an
    # update) only when it lists that candidate explicitly, so the candidate always joins the seed term.
    if seed and (bad := [t.term_id for t in seed.terms if t.term_id.startswith("term:") and t.term_id[5:] not in t.explicit_ids]):
        raise ValueError(f"seed term IDs starting with 'term:' are reserved for induced terms unless the term lists that candidate: {bad}")
    by_key = {ref_key(u.ref): u for u in units}
    decisions = sorted(decisions, key=lambda d: d.decision_id)
    sets = _Sets(sorted(by_key))
    equivalences = [d for d in decisions if d.relation == "equivalent" and d.review_status != "pending"]
    for d in equivalences:
        sets.union(ref_key(d.subject), ref_key(d.object))
    components: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for key in sorted(by_key):
        components[sets.find(key)].append(key)

    conflicts: list[Conflict] = []
    isolated: set[tuple[str, str]] = set()
    for root, members in sorted(components.items()):
        if len(members) < 2:
            continue
        inside = set(members)
        formed = [d for d in equivalences if ref_key(d.subject) in inside]
        seeds = [m for m in members if by_key[m].is_seed]
        clashes = [
            d for d in decisions
            if d.relation in CONTRADICTING and ref_key(d.subject) in inside and ref_key(d.object) in inside
        ]
        code = None
        if len(seeds) > 1:
            code, message = "seed_identity_collision", f"seed terms {[s[1] for s in seeds]} would merge; reviewed identities stay separate"
        elif clashes:
            code, message = "equivalence_contradiction", "equivalences chain these items together, but another decision separates or orders some of them"
        if code:
            isolated |= inside
            conflicts.append(Conflict(
                conflict_id=f"conflict:{members[0][1]}", code=code,  # type: ignore[arg-type]
                members=[by_key[m].ref for m in members], decision_ids=[d.decision_id for d in [*formed, *clashes]], message=message,
            ))

    pending_refs: set[tuple[str, str]] = set()
    for d in decisions:
        if d.relation == "unresolved":
            pending_refs |= {ref_key(d.subject), ref_key(d.object)}

    terms: list[VocabularyTerm] = []
    term_of: dict[tuple[str, str], str] = {}
    for root, members in sorted(components.items()):
        groups = [[m] for m in members] if members[0] in isolated else [members]
        for group in groups:
            units_in = [by_key[m] for m in group]
            candidates = [u for u in units_in if u.candidate is not None]
            seed_unit = next((u for u in units_in if u.is_seed), None)
            formed = [d.decision_id for d in equivalences if ref_key(d.subject) in set(group) and ref_key(d.object) in set(group)]
            proposed = any(d.basis == "model" and d.decision_id in formed for d in equivalences)
            occurrences = sum(u.candidate.stats.occurrences for u in candidates)  # type: ignore[union-attr]
            promotable = sum(u.candidate.stats.promotable_occurrences for u in candidates)  # type: ignore[union-attr]
            if seed_unit:
                term_id, disposition, origin = seed_unit.ref.id, "seed", "seed"
                label = seed_unit.label
            else:
                lead = min(candidates, key=lambda u: (-u.candidate.stats.occurrences, u.ref.id))  # type: ignore[union-attr]
                term_id, origin = f"term:{min(u.ref.id for u in candidates)}", "induced"
                label = lead.label
                if group[0] in isolated:
                    disposition = "conflict"
                elif len(group) > 1:
                    disposition = "merged"
                elif promotable == 0:
                    disposition = "unsupported"
                elif group[0] in pending_refs:
                    disposition = "pending_review"
                else:
                    disposition = "new_concept"
            names: dict[str, str] = {}
            for u in units_in:
                if u.is_seed and u.seed:
                    texts = [u.seed.label, *(a.text for a in u.seed.aliases)]
                else:
                    texts = [u.candidate.label, *(s.label for s in u.candidate.surface_forms), *(a.label for a in u.candidate.aliases)]  # type: ignore[union-attr]
                for text in texts:
                    names.setdefault(squash(text), text)
            names.pop(squash(label), None)
            review = "needs_review" if proposed or disposition in {"pending_review", "conflict"} else "auto"
            term = VocabularyTerm(
                term_id=term_id, kind=units_in[0].kind, label=label, origin=origin, disposition=disposition, review=review,  # type: ignore[arg-type]
                aliases=sorted(names.values(), key=str.casefold), members=sorted(u.ref.id for u in candidates),
                decision_ids=sorted(formed), occurrences=occurrences, promotable_occurrences=promotable,
            )
            terms.append(term)
            for m in group:
                term_of[m] = term_id
    terms.sort(key=lambda t: t.term_id)
    if duplicates := sorted({t.term_id for t in terms if sum(u.term_id == t.term_id for u in terms) > 1}):
        raise ValueError(f"term IDs would collide: {duplicates}; a seed term no longer holds the candidate its ID names")
    by_term = {t.term_id: t for t in terms}

    mappings: list[Mapping] = []
    for unit in units:
        if unit.candidate is None:
            continue
        term = by_term[term_of[ref_key(unit.ref)]]
        for obs in unit.candidate.observations:
            review = "excluded" if not obs.promotable else "needs_review" if term.review == "needs_review" or term.disposition in NO_AUTO else "auto"
            mappings.append(Mapping(
                at=obs.at, candidate_id=unit.candidate.candidate_id, kind=mapping_kind(unit.candidate, obs),
                target=TermTarget(term_id=term.term_id, vocabulary_version=version), review=review,  # type: ignore[arg-type]
                promotable=obs.promotable, exclusion=obs.exclusion,
            ))
    mappings.sort(key=lambda m: (m.at.input_id, m.at.record_id, m.at.path or "", m.candidate_id, m.kind))

    grouped: dict[tuple[str, str, str], list[Decision]] = defaultdict(list)
    for d in decisions:
        if d.relation in ("unresolved", "equivalent", "distinct"):
            continue
        s, o = term_of[ref_key(d.subject)], term_of[ref_key(d.object)]
        if s == o:
            continue
        if d.relation == "broader":
            grouped[("narrower_than", o, s)].append(d)
        elif d.relation == "narrower":
            grouped[("narrower_than", s, o)].append(d)
        elif d.relation == "role_of":
            grouped[("role_of", s, o)].append(d)
        else:
            grouped[("related_to", *sorted((s, o)))].append(d)  # type: ignore[arg-type]
    proposals = [
        Proposal(
            proposal_id=f"proposal:{rel}:{s}->{o}", relation=rel, subject=s, object=o,  # type: ignore[arg-type]
            decision_ids=sorted(d.decision_id for d in ds),
            review_status="accepted" if all(d.review_status == "accepted" for d in ds) else "proposed",
        )
        for (rel, s, o), ds in sorted(grouped.items())
    ]

    items: list[ReviewItem] = []
    for d in decisions:
        if d.relation == "unresolved":
            rejected = d.basis in ("model_rejected", "model_error")
            items.append(ReviewItem(
                item_id=f"{'model_rejected' if rejected else 'pending_pair'}:{d.decision_id}",
                code="model_rejected" if rejected else "pending_pair", refs=[d.subject, d.object], decision_ids=[d.decision_id],
                message=d.rejected_reason or f"unresolved ({d.basis})",
            ))
    for c in conflicts:
        items.append(ReviewItem(item_id=c.conflict_id, code="conflict", refs=c.members, decision_ids=c.decision_ids, message=c.message))
    for t in terms:
        refs = [ItemRef(source="candidate", id=m) for m in t.members]
        if t.disposition == "pending_review":
            items.append(ReviewItem(item_id=f"ambiguous_candidate:{t.term_id}", code="ambiguous_candidate", refs=refs, message="a match was attempted and not decided"))
        elif t.disposition == "unsupported":
            items.append(ReviewItem(item_id=f"unsupported_candidate:{t.term_id}", code="unsupported_candidate", refs=refs, message="no promotable occurrence supports this candidate"))
        elif t.review == "needs_review" and t.disposition == "merged":
            items.append(ReviewItem(item_id=f"needs_review_term:{t.term_id}", code="needs_review_term", refs=refs, decision_ids=t.decision_ids, message="merged on a model proposal"))
    items.sort(key=lambda i: i.item_id)

    info = SeedInfo(seed_id=seed.seed_id, seed_version=seed.seed_version, terms=len(seed.terms)) if seed else None
    return (
        VocabularyFile(vocabulary_version=version, seed=info, terms=terms, conflicts=sorted(conflicts, key=lambda c: c.conflict_id)),
        AlignmentFile(vocabulary_version=version, mappings=mappings, proposals=proposals),
        ReviewFile(items=items),
    )
