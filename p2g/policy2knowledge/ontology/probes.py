"""Deterministic probe evaluation: one document's KG read through one ontology view (a candidate or a release).

The KG supplies the policy-specific structure: rules, their conditions and branches, and the alternatives and
requirements bundles that combine them. Everything a probe names comes from the view, never from raw rule text:
- which rules realize the probe's predicate (the `event_use` mapping of each rule),
- the concept of each argument (the participant's role mapping, a type reference's declaration, an instance's membership),
- the property each guard reads (the `property_reference` mapping of each condition use),
- `within` (published subclass_of edges), merged IDs (redirects) and promoted restrictions (published axioms).

Supported fragment: condition trees of typed checks with equal / not_equal / one_of / not_one_of and ordering of
numbers and same-unit quantities, `yes`/`no` branches, alternatives (any, exactly_one) and requirements (all) bundles,
condition members of a bundle as guards, three-valued (Kleene) logic. Anything else - gates of conditional
relations, exception or applicability bundles over the probe's rules, at_least/at_most, value_ref comparisons,
quantifiers, exists checks, date ordering, more than MAX_PATHS paths - makes the case `untested`, never a guess.
An unmapped or unpublished event, participant or guard makes it `unresolved`; unknown is never read as false.
"""

from dataclasses import dataclass, field
from decimal import Decimal
import itertools
import json

from ..kg_extraction.validation.graph import governing_context
from ..schemas.kg_extraction.condition import AllOf, AnyOf, ConditionTree, NotOf
from ..schemas.kg_extraction.entity import AttributeRef, TypedValue
from ..schemas.kg_extraction.rule import is_inferred
from ..schemas.ontology.build import DraftMapping
from ..schemas.ontology.common import OccurrenceRef
from ..schemas.ontology.ontology import Constraint
from ..schemas.ontology.probes import Answer, GuardReading, PathAnswer, Question, Requirement, Truth
from ..schemas.ontology.release import OntologyRelease, ReleaseMappingsFile
from .induction.profiling import LoadedInput, norm, value_text

MAX_PATHS = 64
MAX_REDIRECTS = 32
NUMERIC = ("number", "quantity")


@dataclass(frozen=True)
class View:
    name: str
    elements: dict[str, str]
    parents: dict[str, dict[str, str]]
    axioms: tuple[Constraint, ...]
    redirects: dict[str, str]
    mappings: dict[tuple[str, str, str], tuple[DraftMapping, ...]]

    def resolve(self, element_id: str) -> str:
        for _ in range(MAX_REDIRECTS):
            if element_id not in self.redirects:
                return element_id
            element_id = self.redirects[element_id]
        raise ValueError(f"redirect chain through {element_id} does not end")

    def ancestors(self, concept: str, reads: set[str]) -> set[str]:
        seen, todo = {concept}, [concept]
        while todo:
            for parent, edge in self.parents.get(todo.pop(), {}).items():
                reads.add(edge)
                if parent not in seen:
                    seen.add(parent)
                    todo.append(parent)
        return seen


def view_of(name: str, ontology: OntologyRelease, mappings: ReleaseMappingsFile) -> View:
    elements = {c.concept_id: "concept" for c in ontology.concepts}
    elements |= {p.property_id: "property" for p in ontology.properties} | {p.predicate_id: "predicate" for p in ontology.predicates}
    elements |= {e.edge_id: "hierarchy_edge" for e in ontology.hierarchy}
    parents: dict[str, dict[str, str]] = {}
    for e in ontology.hierarchy:
        if e.relation == "subclass_of":
            parents.setdefault(e.child, {})[e.parent] = e.edge_id
    grouped: dict[tuple[str, str, str], list[DraftMapping]] = {}
    for m in mappings.mappings:
        grouped.setdefault((m.at.input_id, m.at.record_id, m.at.path or ""), []).append(m)
    return View(
        name=name, elements=elements, parents=parents,
        axioms=tuple(c for c in ontology.constraints if c.level == "ontology_axiom"),
        redirects={m.element_id: m.into for m in ontology.migrations if m.kind == "merge" and m.into},
        mappings={k: tuple(v) for k, v in grouped.items()},
    )


@dataclass
class Evaluation:
    answer: Answer
    reads: set[str] = field(default_factory=set)
    unresolved: list[str] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)
    sources: dict[str, list[OccurrenceRef]] = field(default_factory=dict)


def canon(value: object) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def path_key(path: PathAnswer) -> str:
    """Identity of a path answer, independent of the order its requirements, guards and violations are listed in."""
    data = path.model_dump(mode="json")
    for name in ("requires", "guards", "violations"):
        data[name] = sorted({canon(x): x for x in data[name]}.values(), key=canon)
    return canon(data)


def _and(values: list[Truth]) -> Truth:
    return "false" if "false" in values else "unknown" if "unknown" in values else "true"


def _or(values: list[Truth]) -> Truth:
    return "true" if "true" in values else "unknown" if "unknown" in values else "false"


def _not(value: Truth) -> Truth:
    return {"true": "false", "false": "true", "unknown": "unknown"}[value]  # type: ignore[return-value]


def _number(value: TypedValue) -> Decimal | None:
    return Decimal(str(value.value)) if value.kind in NUMERIC and isinstance(value.value, (int, float)) else None


def compare(operator: str, fact: TypedValue | None, against: TypedValue) -> Truth | None:
    """`fact operator against`; None when the comparison is outside the supported fragment."""
    if fact is None:
        return "unknown"
    if operator in ("one_of", "not_one_of"):
        if against.values is None or fact.values is not None:
            return None
        hit = value_text(fact) in {norm(v) for v in against.values}
        return "true" if hit == (operator == "one_of") else "false"
    left, right = _number(fact), _number(against)
    if (left is None) != (right is None) or fact.unit != against.unit:
        return None
    if operator in ("equal", "not_equal"):
        same = left == right if left is not None else fact.values is None and value_text(fact) == value_text(against)
        return "true" if same == (operator == "equal") else "false"
    if left is None or right is None:
        return None
    held = {"greater_than": left > right, "greater_than_or_equal": left >= right, "less_than": left < right,
            "less_than_or_equal": left <= right}.get(operator)
    return None if held is None else "true" if held else "false"


def shown(value: TypedValue) -> str:
    if value.values is not None:
        return ",".join(sorted(norm(v) for v in value.values))
    return value_text(value) + (f" {value.unit}" if value.unit else "")


def evaluate(kg: LoadedInput, view: View, question: Question, facts: dict[str, TypedValue | None]) -> Evaluation:
    result, input_id = kg.result, kg.input_id
    rules = {r.rule_id: r for r in result.rules}
    conditions = {c.condition_id: c for c in result.conditions}
    bundles = {b.bundle_id: b for b in result.bundles}
    scopes = {s.scope_id: s for s in result.scopes}
    entities = {e.entity_id: e for e in result.entities}
    out = Evaluation(answer=Answer(paths=[]))
    reads = out.reads

    def resolve(element_id: str) -> str:
        resolved = view.resolve(element_id)
        if resolved != element_id:
            reads.update((element_id, resolved))
        return resolved

    def mapped(record: str, path: str, kinds: tuple[str, ...], candidate: str | None = None, promotable: bool = False) -> list[str]:
        found = []
        for m in view.mappings.get((input_id, record, path), ()):
            if m.kind in kinds and m.target is not None and (candidate is None or m.candidate_id == candidate) and (m.promotable or not promotable):
                target = resolve(m.target.element_id)
                if target in view.elements:
                    found.append(target)
        return sorted(set(found))

    predicate = resolve(question.predicate)
    reads.add(predicate)
    facts = {resolve(k): v for k, v in facts.items()}
    for axiom in view.axioms:
        if axiom.kind != "endpoint_type" and axiom.operator == "equal" and not axiom.negated and axiom.value and facts.get(axiom.about) is None:
            facts[axiom.about] = axiom.value  # a promoted restriction decides what the facts leave unknown
            reads.add(axiom.constraint_id)
    for axiom in view.axioms:
        if axiom.kind == "endpoint_type" or axiom.value is None or facts.get(axiom.about) is None:
            continue
        reads.add(axiom.constraint_id)
        held = compare(axiom.operator or "", facts[axiom.about], axiom.value)
        if held is not None and (_not(held) if axiom.negated else held) == "false":
            out.answer.inconsistent.append(axiom.constraint_id)

    def leaf(owner: str, path: str, condition_id: str, guards: list[GuardReading]) -> Truth:
        c = conditions[condition_id]
        if c.subject_ref is None or c.typed_value is None or c.value_ref is not None or c.quantifier is not None:
            out.unsupported.append(f"{condition_id}: only typed checks of a literal are evaluated")
            return "unknown"
        properties = mapped(owner, path, ("property_reference",))
        if len(properties) != 1:
            out.unresolved.append(f"{owner}:{path} ({condition_id}): the guard maps to {properties or 'no published property'}")
            guards.append(GuardReading(property=None, operator=c.operator, value=shown(c.typed_value), outcome="unknown"))
            return "unknown"
        prop = properties[0]
        reads.add(prop)
        outcome = compare(c.operator, facts.get(prop), c.typed_value)
        if outcome is None:
            out.unsupported.append(f"{condition_id}: {c.operator} of {facts.get(prop)} and {c.typed_value} is not evaluated")
            outcome = "unknown"
        guards.append(GuardReading(property=prop, operator=c.operator, value=shown(c.typed_value), outcome=outcome))
        return outcome

    def tree(owner: str, node: ConditionTree, path: str, guards: list[GuardReading]) -> Truth:
        if isinstance(node, str):
            return leaf(owner, path, node, guards)
        if isinstance(node, NotOf):
            return _not(tree(owner, node.not_, f"{path}.not", guards))
        name, children = ("all", node.all_) if isinstance(node, AllOf) else ("any", node.any_)  # type: ignore[union-attr]
        values = [tree(owner, child, f"{path}.{name}[{i}]", guards) for i, child in enumerate(children)]
        return _and(values) if isinstance(node, AllOf) else _or(values)

    def concept(rule_id: str, position: int, target: object) -> str | None:
        path = f"event.participants[{position}]"
        if isinstance(target, TypedValue):
            return f"value:{target.kind}:{shown(target)}"
        if isinstance(target, AttributeRef):
            found = mapped(rule_id, path, ("property_reference",))
        else:
            entity = entities[target]  # type: ignore[index]
            if entity.kind == "role":
                found = mapped(rule_id, path, ("role_use",)) or mapped(entity.entity_id, "", ("role_use",))
            elif entity.kind == "type_reference":
                found = mapped(entity.entity_id, "", ("type_reference",), candidate=f"type:{norm(entity.label)}")
            else:
                found = mapped(entity.entity_id, "", ("membership",))
        if len(found) == 1:
            reads.add(found[0])
            return found[0]
        out.unresolved.append(f"{rule_id}:{path}: maps to {found or 'no published concept'}")
        return None

    realizing = sorted(
        r.rule_id for r in result.rules
        if not is_inferred(r.rule_id) and r.event is not None and predicate in mapped(r.rule_id, "event", ("event_use",), promotable=True)
    )
    if not realizing:
        out.unresolved.append(f"no rule of {input_id} maps to {predicate}")
    targeted = {t for b in result.bundles if b.kind in ("exception", "applicability") for t in b.targets}
    members = {m for b in result.bundles for m in b.members}

    def contains(item: str, seen: frozenset[str] = frozenset()) -> bool:
        if item in rules:
            return item in realizing
        if item not in bundles or item in seen:
            return False
        return any(contains(m, seen | {item}) for m in bundles[item].members)

    def expand(item: str, seen: frozenset[str] = frozenset()) -> list[list[tuple[str, ...]]] | None:
        if item in rules:
            return [[("rule", item)]]
        if item not in bundles:
            return [[]]  # a claim member says nothing about this predicate
        b = bundles[item]
        if item in seen or b.kind in ("exception", "applicability"):
            return None
        parts = []
        for position, member in enumerate(b.members):
            if member in conditions:
                parts.append([[("guard", member, item, f"members[{position}]")]])
                continue
            sub = expand(member, seen | {item})
            if sub is None:
                return None
            parts.append(sub)
        if b.kind == "alternatives" and b.operator in ("any", "exactly_one"):
            paths = [p for part in parts for p in part]
        elif b.kind == "requirements" and b.operator == "all":
            paths = [sum(combo, []) for combo in itertools.product(*parts)]
        else:
            return None
        return paths if len(paths) <= MAX_PATHS else None

    tops = [b.bundle_id for b in sorted(result.bundles, key=lambda b: b.bundle_id) if b.bundle_id not in members]
    tops += [r for r in realizing if r not in members]
    within = resolve(question.within) if question.within else None
    for top in tops:
        if not contains(top):
            continue
        expanded = expand(top)
        if expanded is None:
            out.unsupported.append(f"{top}: the bundle structure is outside the supported fragment")
            continue
        scope_id = bundles[top].scope_id if top in bundles else rules[top].scope_id
        for items in expanded:
            used = [i[1] for i in items if i[0] == "rule" and i[1] in realizing]
            if not used:
                continue
            scope = scopes[scope_id].label if scope_id in scopes else None
            if scope_id is None and len({rules[r].scope_id for r in used}) == 1 and rules[used[0]].scope_id in scopes:
                scope = scopes[rules[used[0]].scope_id].label  # type: ignore[index]
            if question.scope is not None and (scope or "").casefold() != question.scope.casefold():
                continue
            guards: list[GuardReading] = []
            truths: list[Truth] = []
            requires: list[Requirement] = []
            refs: list[OccurrenceRef] = []
            violations: set[str] = set()
            for rule_id in used:
                rule = rules[rule_id]
                refs.append(OccurrenceRef(input_id=input_id, record_id=rule_id))
                if rule_id in targeted or governing_context(result, rule_id)["gates"]:
                    out.unsupported.append(f"{rule_id}: exceptions, applicability limits and gates are not evaluated")
                value = tree(rule_id, rule.condition, "condition", guards) if rule.condition is not None else "true"
                truths.append(_not(value) if rule.branch == "no" else value)
                event = rule.event
                assert event is not None
                roles = [(i, p) for i, p in enumerate(event.participants) if question.role_argument and p.role == question.role_argument]
                if len(roles) > 1:
                    out.unresolved.append(f"{rule_id}: more than one {question.role_argument} participant")
                role = concept(rule_id, roles[0][0], roles[0][1].target) if len(roles) == 1 else None
                arguments = [(i, p) for i, p in enumerate(event.participants) if p.role == question.argument]
                if not arguments:
                    out.unresolved.append(f"{rule_id}: no {question.argument} participant")
                for i, p in arguments:
                    found = concept(rule_id, i, p.target)
                    requires.append(Requirement(
                        concept=found, role=role, qualifiers=sorted(p.qualifiers),
                        negated=event.negated or rule.action.modality in ("must_not", "should_not"),
                    ))
                    for axiom in view.axioms:
                        if axiom.kind == "endpoint_type" and axiom.about == predicate and axiom.argument == question.argument:
                            reads.add(axiom.constraint_id)
                            if found is None or axiom.target not in view.ancestors(found, reads):
                                violations.add(axiom.constraint_id)
            for item in items:
                if item[0] == "guard":
                    refs.append(OccurrenceRef(input_id=input_id, record_id=item[1]))
                    truths.append(leaf(item[2], item[3], item[1], guards))
            if within is not None and any(r.concept is None or within not in view.ancestors(r.concept, reads) for r in requires):
                continue
            status = "ineligible" if violations or _and(truths) == "false" else "eligible" if _and(truths) == "true" else "unknown"
            unique = {canon(g.model_dump(mode="json")): g for g in guards}
            answer = PathAnswer(
                scope=scope, status=status, requires=sorted(requires, key=lambda r: canon(r.model_dump(mode="json"))),  # type: ignore[arg-type]
                guards=[unique[k] for k in sorted(unique)], violations=sorted(violations),
            )
            out.answer.paths.append(answer)
            out.sources.setdefault(path_key(answer), []).extend(refs)
    if within is not None:
        reads.add(within)
    out.answer.paths.sort(key=lambda p: (p.scope or "", path_key(p)))
    out.answer.inconsistent.sort()
    return out
