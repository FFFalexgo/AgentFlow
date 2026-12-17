"""Hierarchy proposals and their reconciliation.

Votes for an edge come from four places, each kept as evidence of its own:
- an explicit, unconditional claim whose normalized predicate is in the structural lexicon below (`A Paystub is a
  Document`): accepted for a definition or assertion, proposed for a normative `rule` claim, deferred when conditional.
  Such a relation is hierarchy evidence, not a domain predicate;
- an extractor `type_hint` on a type reference or role entity (proposed only; a role becomes `role_of`, never a subclass);
- a Stage 2 `narrower_than` or `role_of` proposal;
- a reviewed seed's `broader`.
A child must denote a kind of its parent: a role is never a subclass, an instance belongs to the KG, a parent cannot be
a role. Shared attributes and predicates only yield deferred hypotheses. Cycles defer their unreviewed edges (reviewed
seed edges are never removed), self-loops are deferred, and edges between elements outside the draft are deferred.
Direct edges are kept even when implied by others (`redundant`). Everything is computed from one frozen snapshot in one
pass: deferring an edge cannot create a cycle or enable another edge, so no refinement loop is needed.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from ...schemas.ontology.build import ReviewEntry
from ...schemas.ontology.candidates import RelationCandidate, TypeCandidate
from ...schemas.ontology.common import EvidenceRef
from ...schemas.ontology.ontology import (
    ACYCLIC_RELATIONS, Basis, HierarchyEdge, HierarchyRelation, Provenance, ReasonCode, SeedRef, SourceSupport,
)
from .retrieval import squash
from .snapshot import Snapshot, sources, strong

# Version of the lexicon below; recorded in the draft manifest. Generic structural English, never policy terms.
STRUCTURAL_PREDICATES_VERSION = "structural-predicates/1"
STRUCTURAL_PREDICATES: dict[str, HierarchyRelation] = {
    **dict.fromkeys(
        (
            "isa", "isan", "iskindof", "isakindof", "kindof", "istypeof", "isatypeof", "typeof", "subclassof", "issubclassof",
            "isasubclassof", "subtypeof", "issubtypeof", "isasubtypeof",
        ),
        "subclass_of",
    ),
    **dict.fromkeys(("partof", "ispartof", "isapartof"), "part_of"),
    **dict.fromkeys(("usedfor", "isusedfor"), "used_for"),
    **dict.fromkeys(("roleof", "isroleof", "isaroleof"), "role_of"),
}
RANK = {"accepted": 0, "proposed": 1, "deferred": 2}
MIN_SHARED, MIN_JACCARD = 2, 0.5


@dataclass
class Vote:
    outcome: str
    reason: ReasonCode
    basis: Basis
    sources: list[SourceSupport] = field(default_factory=list)
    derived_from: list[str] = field(default_factory=list)
    seed: SeedRef | None = None


@dataclass
class Proposed:
    relation: HierarchyRelation
    child: str
    parent: str
    votes: list[Vote] = field(default_factory=list)
    outcome: str = "accepted"
    reasons: list[ReasonCode] = field(default_factory=list)

    @property
    def edge_id(self) -> str:
        return f"edge:{self.relation}:{self.child}->{self.parent}"

    @property
    def seeded(self) -> bool:
        return any(v.seed is not None for v in self.votes)


@dataclass
class HierarchyResult:
    edges: list[HierarchyEdge]
    review: list[ReviewEntry]


def _merge_sources(votes: list[Vote]) -> list[SourceSupport]:
    merged: dict[tuple[str, str, str], list[EvidenceRef]] = {}
    refs = {}
    for v in votes:
        for s in v.sources:
            key = (s.at.input_id, s.at.record_id, s.at.path or "")
            refs[key] = s.at
            bucket = merged.setdefault(key, [])
            bucket += [e for e in s.evidence if e not in bucket]
    return [SourceSupport(at=refs[k], evidence=sorted(merged[k], key=lambda e: (e.line, e.status))) for k in sorted(merged)]


class HierarchyBuilder:
    def __init__(self, snapshot: Snapshot) -> None:
        self.s = snapshot
        self.proposed: dict[tuple[str, str, str], Proposed] = {}
        self.rejected: list[ReviewEntry] = []

    def vote(self, relation: HierarchyRelation, child: str | None, parent: str | None, vote: Vote) -> None:
        if child is None or parent is None:
            return
        key = (relation, child, parent)
        self.proposed.setdefault(key, Proposed(relation, child, parent)).votes.append(vote)

    def reject(self, item: str, reason: ReasonCode, message: str, at: list[SourceSupport], derived: list[str]) -> None:
        self.rejected.append(ReviewEntry(
            item_id=f"hierarchy_edge:{item}", element_kind="hierarchy_edge", element_id=item, outcome="rejected",
            reasons=[reason], message=message, sources=[s.at for s in at], derived_from=derived,
        ))

    # --- votes -----------------------------------------------------------------------------------------------

    def from_claims(self) -> None:
        for candidate in self.s.profiles.candidates:
            if not isinstance(candidate, RelationCandidate):
                continue
            relation = STRUCTURAL_PREDICATES.get(squash(candidate.key))
            if relation is None:
                continue
            for o in candidate.observations:
                if o.object is None or o.subject.form != "entity" or o.object.form != "entity":
                    continue
                at = [SourceSupport(at=o.at, evidence=o.evidence)]
                item, derived = f"{o.at.input_id}:{o.at.record_id}", [candidate.candidate_id]
                sk, ok = o.subject.entity_kind, o.object.entity_kind
                said = f"{o.subject.label!r} {candidate.label} {o.object.label!r}"
                if not o.promotable:
                    self.reject(item, "unresolved_claim", f"{said}: the claim is unresolved and is not promoted", at, derived)
                elif sk in ("instance", "variable"):
                    self.reject(item, "instance_belongs_to_kg", f"{said}: an {sk} is a KG fact, not an ontology class", at, derived)
                elif relation == "role_of" and (sk != "role" or ok != "type_reference"):
                    self.reject(item, "role_is_not_a_kind", f"{said}: role_of links a role to the type it qualifies", at, derived)
                elif relation != "role_of" and sk == "role":
                    self.reject(item, "role_is_not_a_kind", f"{said}: a role is played by a kind, it is not a kind of it", at, derived)
                elif relation != "role_of" and ok == "role":
                    self.reject(item, "parent_is_a_role", f"{said}: a role cannot be the parent of a kind", at, derived)
                elif ok not in ("type_reference", "role"):
                    self.reject(item, "instance_belongs_to_kg", f"{said}: the parent is an {ok}, not a class", at, derived)
                else:
                    context = o.context
                    if context.condition_ids or context.gates or context.condition_status in ("conditional", "unresolved"):
                        outcome, reason = "deferred", "conditional_statement"
                    elif o.claim_type == "rule":
                        outcome, reason = "proposed", "non_definition_claim"
                    else:
                        outcome, reason = "accepted", "explicit_definition" if o.claim_type == "definition" else "explicit_statement"
                    self.vote(relation, self.s.own_term(o.subject), self.s.own_term(o.object), Vote(
                        outcome, reason, "explicit_claim", at, derived,  # type: ignore[arg-type]
                    ))

    def from_type_hints(self) -> None:
        for candidate in self.s.profiles.candidates:
            if not isinstance(candidate, TypeCandidate):
                continue
            parent = self.s.term_of.get(candidate.candidate_id)
            for o in candidate.observations:
                if o.via != "type_hint" or o.entity.entity_kind not in ("type_reference", "role"):
                    continue  # an instance's hint is membership: KG data, mapped in alignments
                relation = "role_of" if o.entity.entity_kind == "role" else "subclass_of"
                self.vote(relation, self.s.own_term(o.entity), parent, Vote(  # type: ignore[arg-type]
                    "proposed", "extractor_type_hint", "type_hint", sources([o]), [candidate.candidate_id],
                ))

    def from_stage2(self) -> None:
        evidence = {d.decision_id: d.evidence for d in self.s.decisions.decisions}
        promotable = {
            (o.at.input_id, o.at.record_id, o.at.path) for c in self.s.profiles.candidates for o in c.observations if o.promotable
        }
        for p in self.s.alignment.proposals:
            if p.relation == "related_to":
                continue
            # a decision may cite an excluded (unresolved) occurrence; it never supports an edge
            cites = [c for d in p.decision_ids for c in evidence.get(d, []) if (c.at.input_id, c.at.record_id, c.at.path) in promotable]
            supports = [SourceSupport(at=c.at, evidence=[EvidenceRef(line=c.line, status=c.status)]) for c in cites]
            vote = Vote(
                "accepted" if p.review_status == "accepted" else "proposed",
                "source_supported" if p.review_status == "accepted" else "model_proposed",
                "stage2_decision", supports, [p.proposal_id, *p.decision_ids],
            )
            if p.relation == "role_of":
                self.vote("role_of", p.subject, p.object, vote)
                continue
            child, parent = self.s.kind(p.subject), self.s.kind(p.object)
            if child == "role" and parent == "type":
                self.reject(p.proposal_id, "role_is_not_a_kind", "a role cannot be narrower than a type; it plays it", supports, vote.derived_from)
            elif child == "type" and parent == "role":
                self.reject(p.proposal_id, "parent_is_a_role", "a type cannot be narrower than a role", supports, vote.derived_from)
            elif child != parent or child == "role":
                self.vote("subclass_of", p.subject, p.object, Vote("deferred", "unsupported_hierarchy_kind", "stage2_decision", supports, vote.derived_from))
            else:
                self.vote("subclass_of" if child == "type" else "subproperty_of", p.subject, p.object, vote)

    def from_seed(self) -> None:
        if self.s.seed is None:
            return
        for term in self.s.seed.terms:
            for parent in term.broader:
                ref = SeedRef(seed_id=self.s.seed.seed_id, seed_version=self.s.seed.seed_version, term_id=term.term_id)
                relation = "subclass_of" if term.kind in ("type", "role") else "subproperty_of"
                self.vote(relation, term.term_id, parent, Vote("accepted", "seed", "seed", seed=ref))  # type: ignore[arg-type]

    # --- reconciliation --------------------------------------------------------------------------------------

    def settle(self) -> None:
        for p in self.proposed.values():
            best = min(RANK[v.outcome] for v in p.votes)
            p.outcome = next(o for o, r in RANK.items() if r == best)
            p.reasons = sorted({v.reason for v in p.votes if RANK[v.outcome] == best})
            if p.child == p.parent:
                p.outcome, p.reasons = "deferred", ["self_loop"]
            elif not (self.s.in_draft(p.child) and self.s.in_draft(p.parent)):
                p.outcome, p.reasons = "deferred", ["endpoint_not_in_draft"]
        for relation in ACYCLIC_RELATIONS:
            live = [p for p in self.proposed.values() if p.relation == relation and p.outcome != "deferred"]
            for component in strongly_connected({(p.child, p.parent) for p in live}):
                for p in live:
                    if p.child in component and p.parent in component and not p.seeded:
                        p.outcome, p.reasons = "deferred", ["cycle"]

    def build(self) -> HierarchyResult:
        self.from_claims()
        self.from_type_hints()
        self.from_stage2()
        self.from_seed()
        self.settle()
        edges, review = [], list(self.rejected)
        for key in sorted(self.proposed):
            p = self.proposed[key]
            votes = [v for v in p.votes if p.outcome == "deferred" or v.outcome != "deferred"]
            supports = _merge_sources(votes)
            seed = next((v.seed for v in votes if v.seed), None)
            if p.outcome != "deferred" and not (supports or seed):
                p.outcome, p.reasons = "deferred", ["no_promotable_evidence"]
            elif p.outcome == "accepted" and not seed and not strong(supports):
                p.outcome, p.reasons = "proposed", [*p.reasons, "weak_evidence"]
            derived = sorted({d for v in votes for d in v.derived_from})
            message = f"{p.child} {p.relation} {p.parent}: " + ", ".join(p.reasons)
            review.append(ReviewEntry(
                item_id=f"hierarchy_edge:{p.edge_id}", element_kind="hierarchy_edge", element_id=p.edge_id, outcome=p.outcome,  # type: ignore[arg-type]
                reasons=p.reasons, message=message, sources=[s.at for s in supports], derived_from=derived,
            ))
            if p.outcome in ("accepted", "proposed") and (supports or seed):
                edges.append(HierarchyEdge(
                    edge_id=p.edge_id, relation=p.relation, child=p.child, parent=p.parent, status=p.outcome,  # type: ignore[arg-type]
                    reasons=p.reasons, provenance=Provenance(
                        basis=sorted({v.basis for v in votes}), sources=supports, seed=seed, derived_from=derived,  # type: ignore[arg-type]
                    ),
                ))
        mark_redundant(edges)
        review += self.hypotheses({(e.child, e.parent) for e in edges} | {(p.child, p.parent) for p in self.proposed.values()})
        return HierarchyResult(edges, sorted(review, key=lambda r: r.item_id))

    def hypotheses(self, linked: set[tuple[str, str]]) -> list[ReviewEntry]:
        """Pairs of draft classes that share attributes or predicates: candidate evidence only, always deferred."""
        features: dict[str, set[str]] = defaultdict(set)
        for candidate in self.s.profiles.candidates:
            term = self.s.term_of.get(candidate.candidate_id)
            if isinstance(candidate, TypeCandidate) and self.s.in_draft(term):
                features[term] |= {f"attribute:{c.label}" for c in candidate.attributes}  # type: ignore[index]
                features[term] |= {f"out:{c.label}" for c in candidate.outgoing_predicates}  # type: ignore[index]
                features[term] |= {f"in:{c.label}" for c in candidate.incoming_predicates}  # type: ignore[index]
        inverted: dict[str, set[str]] = defaultdict(set)
        for term, fs in features.items():
            for f in fs:
                inverted[f].add(term)
        pairs = {tuple(sorted(pair)) for terms in inverted.values() for pair in combinations(sorted(terms), 2)}
        out = []
        for a, b in sorted(pairs):
            if (a, b) in linked or (b, a) in linked:
                continue
            shared = features[a] & features[b]
            if len(shared) >= MIN_SHARED and len(shared) / len(features[a] | features[b]) >= MIN_JACCARD:
                out.append(ReviewEntry(
                    item_id=f"hypothesis:{a}~{b}", element_kind="hypothesis", element_id=f"{a}~{b}", outcome="deferred",
                    reasons=["structural_evidence_only"], derived_from=sorted(shared),
                    message=f"{a} and {b} share {sorted(shared)}; shared features never decide a hierarchy",
                ))
        return out


def strongly_connected(edges: set[tuple[str, str]]) -> list[set[str]]:
    """Components with more than one node: nodes that reach each other. Hierarchy graphs are small."""
    graph: dict[str, set[str]] = defaultdict(set)
    for a, b in edges:
        graph[a].add(b)
    reach = {n: _reachable(graph, n) for n in sorted(set(graph) | {b for _, b in edges})}
    found: list[set[str]] = []
    for node in sorted(reach):
        component = {m for m in reach[node] if node in reach[m]} | {node}
        if len(component) > 1 and component not in found:
            found.append(component)
    return found


def _reachable(graph: dict[str, set[str]], start: str) -> set[str]:
    seen: set[str] = set()
    todo = list(graph.get(start, ()))
    while todo:
        node = todo.pop()
        if node not in seen:
            seen.add(node)
            todo += graph.get(node, ())
    return seen


def mark_redundant(edges: list[HierarchyEdge]) -> None:
    """Flag an edge implied by a longer path of in-draft edges of the same relation; it stays as direct evidence."""
    for edge in edges:
        if edge.relation not in ACYCLIC_RELATIONS:
            continue
        graph: dict[str, set[str]] = defaultdict(set)
        for e in edges:
            if e.relation == edge.relation and e is not edge:
                graph[e.child].add(e.parent)
        seen, todo = set(), list(graph[edge.child])
        while todo:
            node = todo.pop()
            if node == edge.parent:
                edge.redundant = True
                break
            if node not in seen:
                seen.add(node)
                todo += graph[node]


def ancestors(edges: list[HierarchyEdge], relation: HierarchyRelation = "subclass_of", accepted_only: bool = True) -> dict[str, set[str]]:
    """Reflexive-transitive ancestors over in-draft edges; by default only accepted edges count as evidence."""
    graph: dict[str, set[str]] = defaultdict(set)
    for e in edges:
        if e.relation == relation and (e.status == "accepted" or not accepted_only):
            graph[e.child].add(e.parent)

    def up(node: str) -> set[str]:
        seen, todo = {node}, [node]
        while todo:
            for parent in graph[todo.pop()]:
                if parent not in seen:
                    seen.add(parent)
                    todo.append(parent)
        return seen

    nodes = set(graph) | {p for ps in graph.values() for p in ps}
    return {n: up(n) for n in nodes}
