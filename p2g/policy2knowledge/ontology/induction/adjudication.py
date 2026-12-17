"""Deterministic and model-assisted decisions for retrieved pairs.

Explicit links decide on their own. Every other pair goes to the model when one is supplied, within a call budget;
otherwise it stays `unresolved`, never guessed. Workers only return proposals: nothing here mutates shared state.
"""

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
import json

from pydantic import ValidationError

from ...schemas.kg_extraction.protocol import Reply
from ...schemas.ontology.alignment import Basis, Cite, Decision, RetrievedPair
from ...schemas.ontology.candidates import Candidate, Count
from ...schemas.ontology.common import OccurrenceRef
from ...schemas.ontology.protocol import AdjudicationRequest, AdjudicationResponse, Excerpt, ItemContext
from ..prompts import ADJUDICATION_INSTRUCTIONS
from .retrieval import Link, Unit

Sender = Callable[[AdjudicationRequest], Reply]
SAME_KIND = ["equivalent", "narrower", "broader", "related", "distinct", "unresolved"]
CROSS_KIND = ["role_of", "related", "distinct", "unresolved"]
STATUS_RANK = {"exact": 0, "line_only": 1, "ambiguous_span": 2, "mention_not_found": 3, "unverified": 4}
USE_FIELDS = (
    "type_hints", "outgoing_predicates", "incoming_predicates", "participant_roles", "attributes", "units", "qualifies",
    "uses", "source_wordings", "modalities",
)


def evidence_id(at: OccurrenceRef, line: int) -> str:
    return f"{at.input_id}:{at.record_id}:{at.path or '-'}:L{line}"


def candidate_cites(candidate: Candidate, limit: int = 3) -> list[tuple[Cite, str | None, str | None]]:
    """Up to LIMIT distinct evidence items, promotable and best resolved first, as (cite, mention, line text)."""
    items = [
        (not obs.promotable, STATUS_RANK[ev.status], obs.at, ev) for obs in candidate.observations for ev in obs.evidence
    ]
    out, seen = [], set()
    for _, _, at, ev in sorted(items, key=lambda t: (t[0], t[1], t[2].input_id, t[2].record_id, t[2].path or "", t[3].line)):
        key = evidence_id(at, ev.line)
        if key not in seen and len(out) < limit:
            seen.add(key)
            out.append((Cite(id=key, at=at, line=ev.line, status=ev.status), ev.mention, ev.line_text))
    return out


def cites_of(*units: Unit) -> list[Cite]:
    return [c for u in units if u.candidate for c, _, _ in candidate_cites(u.candidate)]


def explicit_decision(link: Link, pair: RetrievedPair) -> Decision:
    return Decision(
        decision_id=pair.pair_id, pair_id=pair.pair_id, subject=link.subject.ref, object=link.object.ref,
        relation=link.relation, basis=link.basis, review_status="accepted",  # type: ignore[arg-type]
        evidence=cites_of(link.subject, link.object),
    )


def unresolved(pair: RetrievedPair, basis: Basis, reason: str | None = None) -> Decision:
    return Decision(
        decision_id=pair.pair_id, pair_id=pair.pair_id, subject=pair.a, object=pair.b, relation="unresolved", basis=basis,
        review_status="pending", rejected_reason=reason,
    )


def context(unit: Unit) -> tuple[ItemContext, dict[str, Cite]]:
    uses: dict[str, list[str]] = {}
    excerpts: list[Excerpt] = []
    cites: dict[str, Cite] = {}
    if unit.candidate is not None:
        for name in USE_FIELDS:
            counts: list[Count] | None = getattr(unit.candidate, name, None)
            if counts:
                uses[name] = [c.label for c in counts]
        if unit.owner_type:
            uses["owner_type"] = [unit.owner_type]
        for cite, mention, text in candidate_cites(unit.candidate):
            cites[cite.id] = cite
            excerpts.append(Excerpt(evidence_id=cite.id, line=cite.line, mention=mention, text=text))
        aliases, definition = [a.label for a in unit.candidate.aliases], None
    else:
        seed = unit.seed
        assert seed is not None
        for name in ("type_hints", "predicates", "roles", "attributes"):
            if getattr(seed, name):
                uses[name] = list(getattr(seed, name))
        aliases, definition = [a.text for a in seed.aliases], seed.definition
    item = ItemContext(ref=unit.ref, kind=unit.kind, label=unit.label, aliases=aliases, definition=definition, uses=uses, excerpts=excerpts)
    return item, cites


def request_for(pair: RetrievedPair, a: Unit, b: Unit) -> tuple[AdjudicationRequest, dict[str, Cite]]:
    ctx_a, cites_a = context(a)
    ctx_b, cites_b = context(b)
    request = AdjudicationRequest(
        instructions=ADJUDICATION_INSTRUCTIONS, pair_id=pair.pair_id,
        allowed_relations=SAME_KIND if pair.kind_a == pair.kind_b else CROSS_KIND,  # type: ignore[arg-type]
        a=ctx_a, b=ctx_b, response_schema=AdjudicationResponse.model_json_schema(),
    )
    return request, {**cites_a, **cites_b}


def interpret(pair: RetrievedPair, request: AdjudicationRequest, cites: dict[str, Cite], reply: Reply) -> Decision:
    """Turn a reply into a decision, or into an unresolved decision saying why the reply was refused."""
    if reply.error:
        return unresolved(pair, "model_error", reply.error)
    try:
        response = AdjudicationResponse.model_validate(json.loads(reply.text))
    except (ValueError, ValidationError) as error:
        return unresolved(pair, "model_rejected", f"malformed reply: {str(error).splitlines()[0]}")
    if response.pair_id != pair.pair_id:
        return unresolved(pair, "model_rejected", "reply names a different pair")
    if response.relation not in request.allowed_relations:
        return unresolved(pair, "model_rejected", f"relation {response.relation!r} is not allowed for this pair")
    unknown = sorted(set(response.evidence_ids) - set(cites))
    if unknown:
        return unresolved(pair, "model_rejected", f"unknown evidence IDs {unknown}")
    if response.relation == "unresolved":
        return unresolved(pair, "model")
    if not response.evidence_ids:
        return unresolved(pair, "model_rejected", "no supporting evidence")
    if response.relation == "equivalent" and bool(pair.only_a) != bool(pair.only_b):
        return unresolved(pair, "model_rejected", f"qualifier {pair.only_a or pair.only_b} on one side only cannot be equivalent")
    subject, obj = pair.a, pair.b
    if response.relation == "role_of":
        role_is_a = response.role == "a"
        if (pair.kind_a if role_is_a else pair.kind_b) != "role":
            return unresolved(pair, "model_rejected", "role_of must name the role item as the role")
        subject, obj = (pair.a, pair.b) if role_is_a else (pair.b, pair.a)
    return Decision(
        decision_id=pair.pair_id, pair_id=pair.pair_id, subject=subject, object=obj, relation=response.relation, basis="model",
        review_status="proposed", evidence=[cites[i] for i in sorted(set(response.evidence_ids))], rationale=response.rationale,
    )


def adjudicate(
    pairs: list[tuple[RetrievedPair, Unit, Unit]], send: Sender | None, *, max_calls: int, workers: int = 1,
) -> tuple[list[Decision], int]:
    """Decide PAIRS (in pair_id order). Returns the decisions in that order and the number of model calls made.

    Without a sender every pair stays pending; pairs beyond the call budget stay pending. Concurrent workers return
    the same decisions as the serial path, because each decision depends only on its own request and reply.
    """
    ordered = sorted(pairs, key=lambda t: t[0].pair_id)
    if send is None:
        return [unresolved(p, "no_model") for p, _, _ in ordered], 0
    asked, skipped = ordered[:max_calls], ordered[max_calls:]

    def one(item: tuple[RetrievedPair, Unit, Unit]) -> Decision:
        pair, a, b = item
        request, cites = request_for(pair, a, b)
        try:
            reply = send(request)
        except Exception as error:  # a failed call is recorded and left for review
            return unresolved(pair, "model_error", f"{type(error).__name__}: {error}")
        return interpret(pair, request, cites, reply)

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            decided = list(pool.map(one, asked))
    else:
        decided = [one(item) for item in asked]
    return decided + [unresolved(p, "model_budget") for p, _, _ in skipped], len(asked)
