"""Candidate retrieval: explicit links, an inverted index per feature channel, and transparent weighted Jaccard.

Everything here is deterministic. The channels stay separately observable: `explicit` (IDs, stated aliases, seed
labels, stated role qualifiers), `lexical` (label tokens), `semantic` (definitions, predicates, type hints,
signatures), `role` (participant roles, qualified types) and `attribute` (attributes, owner types, units).
Dense (embedding) retrieval is not implemented: the project configures no embedding capability.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations
import math
import re

from ...schemas.ontology.alignment import (
    Basis, Channel, ChannelScore, ItemRef, RetrievedPair, SeedFile, SeedTerm, TermKind,
)
from ...schemas.ontology.candidates import (
    Candidate, EventTypeCandidate, PropertyCandidate, RelationCandidate, RoleCandidate, TypeCandidate,
)

CHANNELS: tuple[Channel, ...] = ("lexical", "semantic", "role", "attribute")
EQUIVALENCE_KINDS: tuple[TermKind, ...] = ("type", "role", "property", "relation", "event_type")
# Stronger evidence first; a pair keeps the first basis that links it.
BASIS_ORDER: tuple[Basis, ...] = ("explicit_id", "explicit_alias", "seed_alias", "seed_label", "explicit_qualifier")


def tokens(text: str) -> frozenset[str]:
    """Lowercased words; camelCase and snake_case are split, a plural `s` is dropped."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", text)
    words = re.findall(r"[a-z0-9]+", spaced.casefold())
    return frozenset(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in words)


def squash(text: str) -> str:
    """The comparison form of an exact match: case, spaces and punctuation ignored."""
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def ref_key(ref: ItemRef) -> tuple[str, str]:
    return ref.source, ref.id


def pair_id(a: ItemRef, b: ItemRef) -> str:
    return f"{a.source}:{a.id}|{b.source}:{b.id}"


@dataclass
class Unit:
    ref: ItemRef
    kind: TermKind
    label: str
    forms: set[str]  # squashed label, key and surface forms
    stated: list[tuple[str, str | None]]  # squashed aliases the source states, with their owner-type scope
    label_tokens: frozenset[str]
    features: dict[str, set[str]]
    owner_type: str | None = None
    qualifies: set[str] = field(default_factory=set)
    explicit_ids: set[str] = field(default_factory=set)
    candidate: Candidate | None = None
    seed: SeedTerm | None = None

    @property
    def is_seed(self) -> bool:
        return self.seed is not None


@dataclass(frozen=True)
class Link:
    """A deterministic identity or qualifier link between two units: `subject relation object`."""

    basis: Basis
    subject: Unit
    object: Unit
    relation: str


def _norm(text: str) -> str:
    return "_".join(text.casefold().split())


def _prefixed(prefix: str, items: list[str]) -> set[str]:
    return {f"{prefix}:{_norm(i)}" for i in items}


def candidate_unit(candidate: Candidate) -> Unit | None:
    if candidate.kind == "value":
        return None
    features: dict[str, set[str]] = {c: set() for c in CHANNELS}
    forms = {squash(candidate.label), squash(candidate.key), *(squash(s.label) for s in candidate.surface_forms)}
    forms.discard("")
    unit = Unit(
        ref=ItemRef(source="candidate", id=candidate.candidate_id), kind=candidate.kind, label=candidate.label, forms=forms,
        stated=[(squash(a.label), None) for a in candidate.aliases], label_tokens=tokens(candidate.label),
        features=features, candidate=candidate,
    )
    lexical = set(unit.label_tokens) | tokens(candidate.key)
    for form in (*candidate.surface_forms, *candidate.aliases):
        lexical |= tokens(form.label)
    features["lexical"] = lexical
    match candidate:
        case TypeCandidate():
            features["semantic"] = (
                _prefixed("hint", [c.label for c in candidate.type_hints])
                | _prefixed("out", [c.label for c in candidate.outgoing_predicates])
                | _prefixed("in", [c.label for c in candidate.incoming_predicates])
            )
            features["role"] = _prefixed("pr", [c.label for c in candidate.participant_roles]) | {f"q:{_norm(candidate.key)}"}
            features["attribute"] = _prefixed("attr", [c.label for c in candidate.attributes]) | _prefixed("unit", [c.label for c in candidate.units])
        case RoleCandidate():
            unit.qualifies = {squash(c.label) for c in candidate.qualifies}
            features["role"] = _prefixed("q", [c.label for c in candidate.qualifies])
            features["semantic"] = {f"pl:{t}" for o in candidate.observations for p in o.players for t in p.type_keys}
        case PropertyCandidate():
            unit.owner_type = candidate.owner_type
            features["attribute"] = (
                _prefixed("attr", [candidate.attribute]) | _prefixed("unit", [c.label for c in candidate.units]) | ({f"owner:{candidate.owner_type}"} if candidate.owner_type else set())
            )
        case RelationCandidate():
            for signature in candidate.signatures:
                for side, argument in (("subj", signature.subject), ("obj", signature.object)):
                    features["semantic"] |= {f"{side}:{k}" for k in argument.type_keys}
            for wording in candidate.source_wordings:
                features["semantic"] |= {f"w:{t}" for t in tokens(wording.label)}
        case EventTypeCandidate():
            features["semantic"] = _prefixed("mod", [c.label for c in candidate.modalities])
            for wording in candidate.source_wordings:
                features["semantic"] |= {f"w:{t}" for t in tokens(wording.label)}
            features["role"] = _prefixed("pr", [r.role for r in candidate.roles])
    return unit


def seed_unit(term: SeedTerm) -> Unit:
    features: dict[str, set[str]] = {c: set() for c in CHANNELS}
    lexical = set(tokens(term.label))
    for alias in term.aliases:
        lexical |= tokens(alias.text)
    features["lexical"] = lexical
    features["semantic"] = (
        {f"d:{t}" for t in tokens(term.definition or "")} | _prefixed("hint", term.type_hints) | _prefixed("out", term.predicates)
    )
    features["role"] = _prefixed("pr", term.roles)
    features["attribute"] = _prefixed("attr", term.attributes) | ({f"owner:{term.owner_type}"} if term.owner_type else set())
    return Unit(
        ref=ItemRef(source="seed", id=term.term_id), kind=term.kind, label=term.label, forms={squash(term.label)},
        stated=[(squash(a.text), a.owner_type) for a in term.aliases], label_tokens=tokens(term.label), features=features,
        owner_type=term.owner_type, explicit_ids=set(term.explicit_ids), seed=term,
    )


def build_units(candidates: list[Candidate], seed: SeedFile | None) -> list[Unit]:
    units = [u for c in candidates if (u := candidate_unit(c)) is not None]
    units += [seed_unit(t) for t in seed.terms] if seed else []
    return sorted(units, key=lambda u: ref_key(u.ref))


def compatible(a: Unit, b: Unit) -> bool:
    """Same kind, or a role with a type (role_of is the only relation across kinds). Seeds are never compared with seeds."""
    if a.is_seed and b.is_seed:
        return False
    return a.kind == b.kind or {a.kind, b.kind} == {"role", "type"}


def _orient(a: Unit, b: Unit) -> tuple[Unit, Unit]:
    return (a, b) if ref_key(a.ref) <= ref_key(b.ref) else (b, a)


def _owner_ok(a: Unit, b: Unit) -> bool:
    return not (a.owner_type and b.owner_type and a.owner_type != b.owner_type)


def explicit_links(units: list[Unit]) -> dict[str, Link]:
    """Deterministic links, one per pair. Plain label equality links only to an unambiguous seed label."""
    seed_labels: dict[tuple[TermKind, str], int] = defaultdict(int)
    for unit in units:
        if unit.is_seed:
            seed_labels[(unit.kind, squash(unit.label))] += 1
    found: dict[str, list[Link]] = defaultdict(list)

    def add(basis: Basis, subject: Unit, obj: Unit, relation: str = "equivalent") -> None:
        a, b = _orient(subject, obj)
        found[pair_id(a.ref, b.ref)].append(Link(basis, subject, obj, relation))

    for a, b in combinations(units, 2):
        if not compatible(a, b):
            continue
        if a.kind == b.kind:
            if a.is_seed != b.is_seed:
                seed, cand = (a, b) if a.is_seed else (b, a)
                if cand.ref.id in seed.explicit_ids:
                    add("explicit_id", cand, seed)
            if _owner_ok(a, b):
                for owner, other in ((a, b), (b, a)):
                    hit = any(
                        alias in other.forms and (scope is None or scope == other.owner_type) for alias, scope in owner.stated
                    )
                    if hit:
                        add("seed_alias" if owner.is_seed else "explicit_alias", a, b)
                        break
                else:
                    seed, cand = (a, b) if a.is_seed else (b, a)
                    if seed.is_seed != cand.is_seed and squash(seed.label) in cand.forms and seed_labels[(seed.kind, squash(seed.label))] == 1:
                        add("seed_label", cand, seed)
        else:
            role, kind_unit = (a, b) if a.kind == "role" else (b, a)
            if role.qualifies & kind_unit.forms:
                add("explicit_qualifier", role, kind_unit, "role_of")
    links: dict[str, Link] = {}
    for key, options in found.items():
        links[key] = min(options, key=lambda link: BASIS_ORDER.index(link.basis))  # type: ignore[arg-type]
    return links


def idf(units: list[Unit]) -> dict[str, dict[str, float]]:
    weights: dict[str, dict[str, float]] = {}
    for channel in CHANNELS:
        df: dict[str, int] = defaultdict(int)
        for unit in units:
            for feature in unit.features[channel]:
                df[feature] += 1
        weights[channel] = {f: 1.0 + math.log(len(units) / n) for f, n in df.items()}
    return weights


def weighted_jaccard(a: set[str], b: set[str], weight: dict[str, float]) -> float:
    union = a | b
    if not union:
        return 0.0
    return sum(weight[f] for f in a & b) / sum(weight[f] for f in union)


def retrieve(
    units: list[Unit], links: dict[str, Link], *, top_k: int, min_score: float, exhaustive: bool = False,
) -> list[RetrievedPair]:
    """Per-channel top-k neighbours of every unit, plus every explicit link, deduplicated and stably ordered.

    Ties break on the neighbour's reference, so arrival order never matters.
    """
    weights = idf(units)
    by_ref = {ref_key(u.ref): u for u in units}
    retrieved: dict[str, set[Channel]] = defaultdict(set)
    ends: dict[str, tuple[Unit, Unit]] = {}

    def note(a: Unit, b: Unit, channel: Channel | None) -> None:
        x, y = _orient(a, b)
        key = pair_id(x.ref, y.ref)
        ends[key] = (x, y)
        if channel:
            retrieved[key].add(channel)
        else:
            retrieved[key]

    for link in links.values():
        note(link.subject, link.object, "explicit")
    if exhaustive:
        for a, b in combinations(units, 2):
            if compatible(a, b):
                note(a, b, None)
    else:
        for channel in CHANNELS:
            index: dict[str, list[Unit]] = defaultdict(list)
            for unit in units:
                for feature in unit.features[channel]:
                    index[feature].append(unit)
            for unit in units:
                scored: dict[tuple[str, str], float] = {}
                for feature in unit.features[channel]:
                    for other in index[feature]:
                        if other is not unit and compatible(unit, other) and ref_key(other.ref) not in scored:
                            scored[ref_key(other.ref)] = weighted_jaccard(unit.features[channel], other.features[channel], weights[channel])
                ranked = sorted(((s, k) for k, s in scored.items() if s >= min_score), key=lambda sk: (-sk[0], sk[1]))
                for _, other_key in ranked[:top_k]:
                    note(unit, by_ref[other_key], channel)
    pairs = []
    for key in sorted(retrieved):
        a, b = ends[key]
        scores = [ChannelScore(channel=c, score=round(weighted_jaccard(a.features[c], b.features[c], weights[c]), 6)) for c in CHANNELS]
        if key in links:
            scores.insert(0, ChannelScore(channel="explicit", score=1.0))
        channels = [s for s in scores if s.channel in retrieved[key]] or [s for s in scores[:1]]
        pairs.append(RetrievedPair(
            pair_id=key, a=a.ref, b=b.ref, kind_a=a.kind, kind_b=b.kind, channels=channels, scores=scores,
            only_a=sorted(a.label_tokens - b.label_tokens), only_b=sorted(b.label_tokens - a.label_tokens),
        ))
    return pairs
