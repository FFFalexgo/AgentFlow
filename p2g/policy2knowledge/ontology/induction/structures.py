"""Structures: the typed terms of events, claims and calculations, read from validated 2.5 extraction results.

Nothing here executes an expression or reads anything but the extraction results and the Stage 2 alignment it is
given. Inferred do-nothing rules are never read; unresolved claims are excluded; rules without an event are reported.
"""

from dataclasses import dataclass, field

from ...schemas.kg_extraction.condition import AllOf, AnyOf, ConditionTree, NotOf, condition_ids
from ...schemas.kg_extraction.entity import AttributeRef, Operand, TypedValue
from ...schemas.kg_extraction.information import Expression
from ...schemas.kg_extraction.rule import is_inferred
from ...schemas.ontology.alignment import AlignmentFile, VocabularyFile
from ...schemas.ontology.common import EvidenceRef, OccurrenceRef
from ...schemas.ontology.patterns import (
    Abstention, Attr, Con, Cond, Ent, Guard, GuardCondition, Lit, StructureKind, Sym, Term,
)

from .profiling import Collector, InputProfiler, LoadedInput, norm


@dataclass
class Lookup:
    """What the frozen Stage 2 output says about candidates and occurrences."""

    vocabulary_version: str
    term_of_candidate: dict[str, str]
    term_at: dict[tuple[str, str, str], str]
    review_terms: set[str] = field(default_factory=set)

    @property
    def known_terms(self) -> set[str]:
        return set(self.term_of_candidate.values())

    def term(self, candidate_id: str) -> str:
        """The vocabulary term of a candidate; the candidate itself when the alignment does not cover it."""
        return self.term_of_candidate.get(candidate_id, candidate_id)


def build_lookup(alignment: AlignmentFile, vocabulary: VocabularyFile) -> Lookup:
    if alignment.vocabulary_version != vocabulary.vocabulary_version:
        raise ValueError(
            f"alignment.json is for vocabulary {alignment.vocabulary_version!r} but vocabulary.json is "
            f"{vocabulary.vocabulary_version!r}"
        )
    of_candidate: dict[str, str] = {}
    at: dict[tuple[str, str, str], str] = {}
    for mapping in alignment.mappings:
        term = mapping.target.term_id
        if of_candidate.setdefault(mapping.candidate_id, term) != term:
            raise ValueError(f"candidate {mapping.candidate_id} maps to more than one term")
        if mapping.kind in ("event_use", "relationship_use"):
            at[mapping.at.input_id, mapping.at.record_id, mapping.kind] = term
    review = {t.term_id for t in vocabulary.terms if t.review == "needs_review" or t.disposition in ("conflict", "pending_review", "unsupported")}
    return Lookup(alignment.vocabulary_version, of_candidate, at, review)


@dataclass(frozen=True)
class Structure:
    at: OccurrenceRef
    kind: StructureKind
    owner_kind: str
    block: str
    term: Term
    guard: Guard
    evidence: list[EvidenceRef]
    term_id: str | None
    alternation: tuple[tuple[str, int | None], ...]
    sorts: tuple[str, ...]


def token(term: Term) -> str:
    """The shape of a term one level down; the blocking key never looks at values, so differences are logged, not hidden."""
    if isinstance(term, Con):
        return f"con:{term.head}" if term.head.startswith("arg:") else "con"
    return {"entity": "ent", "attribute": "attr", "literal": "lit"}.get(term.node) or f"sym:{getattr(term, 'role', '')}"


def sorts_of(term: Term) -> list[str]:
    if isinstance(term, Ent):
        return [term.sort] if term.sort else []
    if isinstance(term, Con):
        return [s for a in term.args for s in sorts_of(a)]
    return sorts_of(term.owner) if isinstance(term, Attr) else []


def cond_tree(tree: ConditionTree | None) -> Cond | None:
    if tree is None:
        return None
    if isinstance(tree, str):
        return Cond(op="leaf", condition_id=tree)
    if isinstance(tree, NotOf):
        return Cond(op="not", children=[cond_tree(tree.not_)])  # type: ignore[list-item]
    name, children = ("all", tree.all_) if isinstance(tree, AllOf) else ("any", tree.any_)
    return Cond(op=name, children=[cond_tree(c) for c in children])  # type: ignore[arg-type,misc]


class StructureBuilder:
    def __init__(self, loaded: LoadedInput, lookup: Lookup) -> None:
        self.loaded, self.lookup = loaded, lookup
        self.input_id = loaded.input_id
        self.profiler = InputProfiler(loaded, Collector())
        self.entities = self.profiler.entities

    # --- terms -------------------------------------------------------------------------------------------

    def entity(self, entity_id: str) -> Ent:
        entity = self.entities[entity_id]
        own = {"type_reference": f"type:{norm(entity.label)}", "role": f"role:{norm(entity.label)}"}.get(entity.kind)
        ident = f"concept:{self.lookup.term(own)}" if own else f"entity:{self.input_id}:{entity_id}"
        if own:
            keys = [norm(entity.type_hint)] if entity.type_hint else []
        else:
            keys = self.profiler.type_keys(entity)
        sorts = {self.lookup.term(f"type:{k}") for k in keys}
        return Ent(ident=ident, entity_kind=entity.kind, sort=next(iter(sorts)) if len(sorts) == 1 else None, label=entity.label)

    def operand(self, operand: Operand) -> Term:
        if isinstance(operand, TypedValue):
            return Lit(value=operand)
        if isinstance(operand, AttributeRef):
            return Attr(owner=self.entity(operand.entity_id), attribute=norm(operand.attribute))
        return self.entity(operand)

    def expression(self, expression: Expression | Operand) -> Term:
        if isinstance(expression, Expression):
            return Con(head=f"expr:{expression.operator}", args=[self.expression(o) for o in expression.operands])
        return self.operand(expression)

    @staticmethod
    def optional(name: str, value: str | None, fixed: bool) -> Term:
        return Sym(role=name, value=value, fixed=fixed) if value else Con(head=f"absent:{name}")

    # --- guards ------------------------------------------------------------------------------------------

    def guard(self, kind: str, owner: str, tree: ConditionTree | None) -> Guard:
        leaves = []
        for condition_id in dict.fromkeys(condition_ids(tree)):
            c = self.profiler.conditions[condition_id]
            leaves.append(GuardCondition(
                condition_id=condition_id, subject=c.subject, operator=c.operator, value=c.value, subject_ref=c.subject_ref,
                typed_value=c.typed_value, value_ref=c.value_ref, quantifier=c.quantifier, period=c.period,
            ))
        return Guard(context=self.profiler.context(kind, owner), condition=cond_tree(tree), conditions=sorted(leaves, key=lambda x: x.condition_id))

    # --- structures --------------------------------------------------------------------------------------

    def make(self, kind: StructureKind, owner_kind: str, owner: str, term: Con, tree: ConditionTree | None,
             evidence: list[EvidenceRef], term_id: str | None) -> Structure:
        guard = self.guard(owner_kind, owner, tree)
        alternation = tuple(sorted(
            {(b.operator, b.count) for b in guard.context.bundles if b.kind == "alternatives" and b.role == "member"},
            key=lambda x: (x[0], x[1] or 0),
        ))
        return Structure(
            at=OccurrenceRef(input_id=self.input_id, record_id=owner), kind=kind, owner_kind=owner_kind,
            block=f"{kind}|{term.head}|" + ",".join(token(a) for a in term.args), term=term, guard=guard,
            evidence=evidence, term_id=term_id, alternation=alternation, sorts=tuple(sorted(set(sorts_of(term)))),
        )

    def build(self) -> tuple[list[Structure], list[Abstention]]:
        structures: list[Structure] = []
        abstentions: list[Abstention] = []
        p, result = self.profiler, self.loaded.result

        def skip(code: str, kind: StructureKind, record: str, message: str) -> None:
            abstentions.append(Abstention(
                abstention_id=f"{code}:{self.input_id}:{record}", code=code, kind=kind,  # type: ignore[arg-type]
                at=OccurrenceRef(input_id=self.input_id, record_id=record), message=message,
            ))

        for rule in sorted(result.rules, key=lambda r: r.rule_id):
            if is_inferred(rule.rule_id):
                continue
            if rule.event is None:
                skip("rule_without_event", "event", rule.rule_id, "the rule has no event, so there is no structure to read")
                continue
            event = rule.event
            candidate = f"event_type:{norm(event.predicate)}"
            term_id = self.lookup.term_at.get((self.input_id, rule.rule_id, "event_use"))
            args: list[Term] = [
                Sym(role="actor", value=rule.action.actor, fixed=True), Sym(role="modality", value=rule.action.modality, fixed=True),
                Sym(role="polarity", value=rule.branch or "yes", fixed=True),
                Sym(role="negated", value=str(event.negated).lower(), fixed=True),
                self.optional("temporal", event.temporal, False),
            ]
            for participant in event.participants:
                args.append(Con(head=f"arg:{participant.role}", args=[
                    self.operand(participant.target), *(Sym(role="qualifier", value=q, fixed=True) for q in participant.qualifiers),
                ]))
            term = Con(head=f"event:{term_id or self.lookup.term(candidate)}", args=args, label=event.predicate)
            structures.append(self.make("event", "rule", rule.rule_id, term, rule.condition, p.lines(rule.original_line), term_id))

        for claim_id in sorted(p.index.claims):
            claim = p.index.claims[claim_id][0]
            if claim_id in p.unresolved:
                skip("unresolved_claim_excluded", "claim", claim_id, "the claim's condition is unresolved, so it is not promoted")
                continue
            candidate = f"relation:{norm(claim.predicate)}"
            term_id = self.lookup.term_at.get((self.input_id, claim_id, "relationship_use"))
            term = Con(head=f"claim:{claim.claim_type}:{term_id or self.lookup.term(candidate)}", args=[
                self.operand(claim.subject),
                self.operand(claim.object) if claim.object is not None else Con(head="absent:object"),
                self.optional("period", claim.period, False),
            ], label=claim.predicate)
            structures.append(self.make(
                "claim", "claim", claim_id, term, claim.condition, p.owner_evidence("claim", claim_id), term_id,
            ))

        for calculation_id in sorted(p.index.calculations):
            calculation = p.index.calculations[calculation_id][0]
            term = Con(head=f"calc:{calculation.outcome}", args=[
                self.operand(calculation.output),
                self.expression(calculation.expression) if calculation.expression else Con(head="absent:expression"),
                self.optional("unit", calculation.unit, True), self.optional("rounding", calculation.rounding, True),
                self.optional("period", calculation.period, False),
            ])
            structures.append(self.make(
                "calculation", "calculation", calculation_id, term, calculation.condition,
                p.owner_evidence("calculation", calculation_id), None,
            ))
        return structures, abstentions
