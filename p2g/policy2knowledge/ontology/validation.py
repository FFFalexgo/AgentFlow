"""Cross-record checks of the patterns and draft artifacts that the Pydantic models cannot express."""

from collections import Counter, defaultdict

from ..schemas.ontology.build import Check, DraftAlignmentsFile, DraftReviewFile, ProfilesFile, ValidationFile
from ..schemas.ontology.common import RELEASE_SEED_ID
from ..schemas.ontology.ontology import ACYCLIC_RELATIONS, OntologyDraft
from ..schemas.ontology.patterns import Cond, Ent, PatternsFile
from ..schemas.ontology.release import OntologyRelease, ReleaseMappingsFile
from .induction.snapshot import strong
from .induction.terms import key, substitute, variables


def leaves(tree: Cond | None) -> list[str]:
    if tree is None:
        return []
    return [tree.condition_id] if tree.op == "leaf" and tree.condition_id else [c for child in tree.children for c in leaves(child)]


def check_patterns(artifact: PatternsFile) -> list[str]:
    """Every violation found; an empty list means the artifact is internally consistent."""
    problems: list[str] = []
    ids = Counter(p.pattern_id for p in artifact.patterns)
    problems += [f"duplicate pattern ID {i}" for i, n in ids.items() if n > 1]
    seen: Counter[tuple[str, str]] = Counter()
    for pattern in artifact.patterns:
        declared = [v.name for v in pattern.variables]
        used = set(variables(pattern.body))
        if len(set(declared)) != len(declared) or used != set(declared):
            problems.append(f"{pattern.pattern_id}: declared variables {sorted(declared)} differ from those the body uses {sorted(used)}")
        if not pattern.generalized and (declared or len(pattern.occurrences) != 1):
            problems.append(f"{pattern.pattern_id}: a non-generalized pattern has one occurrence and no variables")
        if pattern.generalized and len(pattern.occurrences) < 2:
            problems.append(f"{pattern.pattern_id}: a generalized pattern needs at least two occurrences")
        sorts = {v.name: v for v in pattern.variables}
        for occurrence in pattern.occurrences:
            seen[occurrence.at.input_id, occurrence.at.record_id] += 1
            where = f"{pattern.pattern_id} at {occurrence.at.input_id}:{occurrence.at.record_id}"
            bound = [b.variable for b in occurrence.substitution]
            if sorted(bound) != sorted(declared):
                problems.append(f"{where}: substitution binds {sorted(bound)}, expected {sorted(declared)}")
                continue
            restored = substitute(pattern.body, {b.variable: b.term for b in occurrence.substitution})
            if key(restored) != key(occurrence.original):
                problems.append(f"{where}: the substitution does not restore the original structure")
            for b in occurrence.substitution:
                variable = sorts[b.variable]
                if isinstance(b.term, Ent) and b.term.sort and variable.sort and b.term.sort != variable.sort:
                    problems.append(f"{where}: {b.variable} has type {variable.sort} but is bound to type {b.term.sort}")
                if b.term.node != variable.form:
                    problems.append(f"{where}: {b.variable} is a {variable.form} variable bound to a {b.term.node}")
            defined = {c.condition_id for c in occurrence.guard.conditions}
            if missing := sorted(set(leaves(occurrence.guard.condition)) - defined):
                problems.append(f"{where}: guard conditions {missing} are not defined")
        documents = Counter(o.at.input_id for o in pattern.occurrences)
        if (pattern.support.occurrences, pattern.support.documents) != (len(pattern.occurrences), len(documents)) or {
            c.label: c.count for c in pattern.support.per_document
        } != dict(documents):
            problems.append(f"{pattern.pattern_id}: support does not match its occurrences")
    problems += [f"{i}:{r} occurs in more than one pattern" for (i, r), n in seen.items() if n > 1]
    if len({a.abstention_id for a in artifact.abstentions}) != len(artifact.abstentions):
        problems.append("duplicate abstention IDs")
    inputs = set(artifact.inputs)
    for pattern in artifact.patterns:
        problems += [f"{pattern.pattern_id}: occurrence input {o.at.input_id} is not a listed input" for o in pattern.occurrences if o.at.input_id not in inputs]
    return problems


def check_release(release: OntologyRelease, mappings: ReleaseMappingsFile, profiles: ProfilesFile | None = None) -> list[Check]:
    """Structural checks of a candidate or released ontology: the draft checks on the published subset, plus closure
    (nothing published references an unpublished element), migrations, identities and sources."""
    from .elements import element_index, references

    active = sorted(s.input_id for s in release.sources if s.status == "active")
    view = OntologyDraft(
        revision=release.revision, vocabulary_version=release.vocabulary_version, inputs=active or ["none"],
        **{name: getattr(release, name) for name in ("concepts", "properties", "predicates", "hierarchy", "enumerations", "constraints")},
    )
    alignments = DraftAlignmentsFile(revision=mappings.revision, vocabulary_version=mappings.vocabulary_version, mappings=mappings.mappings)
    checks = [c for c in check_draft(view, alignments, None, profiles, None).checks if c.name not in ("review_consistency", "coverage")]
    published = element_index(release)
    problems = [f"{i}: references unpublished {sorted(references(k, e) - set(published))}" for i, (k, e) in sorted(published.items()) if references(k, e) - set(published)]
    checks.append(_check("closure", len(published), problems))
    problems = []
    moved = {m.element_id for m in release.migrations if m.kind in ("merge", "retire")}
    problems += [f"{i}: merged or retired, yet published" for i in sorted(moved & set(published))]
    redirects = {m.element_id: m.into for m in release.migrations if m.kind == "merge"}
    for source, target in sorted(redirects.items()):
        seen = {source}
        while target in redirects and target not in seen:
            seen.add(target)
            target = redirects[target]
        if target not in published:
            problems.append(f"{source}: redirects to {target}, which is not published")
    members = Counter(m for i in release.identities for m in i.members)
    problems += [f"identity of unpublished {i.element_id}" for i in release.identities if i.element_id not in published]
    problems += [f"candidate {m} belongs to {n} elements" for m, n in sorted(members.items()) if n > 1]
    if mappings.release_id != release.release_id:
        problems.append(f"mappings belong to release {mappings.release_id}, the ontology to {release.release_id}")
    checks.append(_check("migrations_and_identities", len(release.migrations) + len(release.identities), problems))
    ids = Counter(s.input_id for s in release.sources)
    problems = [f"source {i} listed {n} times" for i, n in sorted(ids.items()) if n > 1]
    for i, (_, e) in sorted(published.items()):
        problems += [f"{i}: cites {s.at.input_id}, which is not an active source" for s in e.provenance.sources if s.at.input_id not in active]
        if e.provenance.seed is not None and e.provenance.seed.seed_id == RELEASE_SEED_ID:
            problems.append(f"{i}: cites the release-derived seed as provenance")
    checks.append(_check("sources", len(published), problems))
    return checks


def _check(name: str, checked: int, problems: list[str], warn: bool = False) -> Check:
    return Check(name=name, status="pass" if not problems else "warn" if warn else "fail", checked=checked, problems=problems)


def _cycles(edges: list[tuple[str, str]]) -> list[str]:
    graph: dict[str, set[str]] = defaultdict(set)
    for a, b in edges:
        graph[a].add(b)
    found = []
    for start in sorted(graph):
        seen, todo = set(), list(graph[start])
        while todo:
            node = todo.pop()
            if node == start:
                found.append(start)
                break
            if node not in seen:
                seen.add(node)
                todo += graph[node]
    return found


def check_draft(
    draft: OntologyDraft, alignments: DraftAlignmentsFile | None = None, review: DraftReviewFile | None = None,
    profiles: ProfilesFile | None = None, patterns: PatternsFile | None = None,
) -> ValidationFile:
    """Cross-record checks of a draft. Checks needing a missing companion artifact are skipped, never passed silently:
    they are reported as warnings."""
    checks: list[Check] = []
    concepts = {c.concept_id: c for c in draft.concepts}
    props = {p.property_id: p for p in draft.properties}
    preds = {p.predicate_id: p for p in draft.predicates}
    elements: dict[str, object] = {**concepts, **props, **preds}

    ids = Counter([*(c.concept_id for c in draft.concepts), *(p.property_id for p in draft.properties), *(p.predicate_id for p in draft.predicates),
                   *(e.edge_id for e in draft.hierarchy), *(e.enumeration_id for e in draft.enumerations), *(c.constraint_id for c in draft.constraints)])
    checks.append(_check("unique_ids", len(ids), [f"duplicate ID {i}" for i, n in sorted(ids.items()) if n > 1]))

    problems = []
    for e in draft.hierarchy:
        child, parent = elements.get(e.child), elements.get(e.parent)
        if child is None or parent is None:
            problems.append(f"{e.edge_id}: endpoint not in the draft")
        elif e.relation == "role_of" and not (e.child in concepts and concepts[e.child].kind == "role" and e.parent in concepts and concepts[e.parent].kind == "class"):
            problems.append(f"{e.edge_id}: role_of must link a role to a class")
        elif e.relation in ("subclass_of", "part_of", "used_for") and not (e.child in concepts and e.parent in concepts and concepts[e.child].kind == concepts[e.parent].kind):
            problems.append(f"{e.edge_id}: {e.relation} must link two concepts of one kind")
        elif e.relation == "subclass_of" and concepts[e.child].kind == "role" and not e.provenance.seed:
            problems.append(f"{e.edge_id}: only a reviewed seed may order roles")
        elif e.relation == "subproperty_of" and not (
            e.child in props and e.parent in props or e.child in preds and e.parent in preds and preds[e.child].kind == preds[e.parent].kind
        ):
            problems.append(f"{e.edge_id}: subproperty_of must link two properties or two predicates of one kind")
    for p in draft.properties:
        problems += [f"{p.property_id}: domain {d} is not a draft class" for d in p.domain if d not in concepts or concepts[d].kind != "class"]
    for p in draft.predicates:
        for a in p.arguments:
            problems += [f"{p.predicate_id}.{a.name}: observed type {t.label} is not a draft concept" for t in a.observed_types if t.label not in concepts]
            if a.abstraction and a.abstraction not in concepts:
                problems.append(f"{p.predicate_id}.{a.name}: abstraction {a.abstraction} is not a draft concept")
        for sig in p.signatures:
            problems += [f"{sig.signature_id}: endpoint type {sl.endpoint.type_id} is not a draft concept" for sl in sig.slots if sl.endpoint.type_id and sl.endpoint.type_id not in concepts]
    problems += [f"{e.enumeration_id}: property {e.property_id} is not in the draft" for e in draft.enumerations if e.property_id not in props]
    for c in draft.constraints:
        if c.about not in props and c.about not in preds:
            problems.append(f"{c.constraint_id}: about {c.about} is not a draft property or predicate")
        if c.kind == "endpoint_type" and c.target not in concepts:
            problems.append(f"{c.constraint_id}: target {c.target} is not a draft concept")
        if c.kind == "comparison" and c.target and c.target not in props:
            problems.append(f"{c.constraint_id}: compared property {c.target} is not in the draft")
    checks.append(_check("references", len(draft.hierarchy) + len(draft.properties) + len(draft.predicates) + len(draft.constraints), problems))

    problems = []
    for relation in ACYCLIC_RELATIONS:
        problems += [f"{relation} cycle through {n}" for n in _cycles([(e.child, e.parent) for e in draft.hierarchy if e.relation == relation])]
    checks.append(_check("acyclic", len(draft.hierarchy), problems))

    problems = []
    accepted = defaultdict(set)
    for e in draft.hierarchy:
        if e.relation == "subclass_of" and e.status == "accepted":
            accepted[e.child].add(e.parent)

    def up(node: str) -> set[str]:
        seen, todo = {node}, [node]
        while todo:
            for parent in accepted[todo.pop()]:
                if parent not in seen:
                    seen.add(parent)
                    todo.append(parent)
        return seen

    for p in draft.predicates:
        names = {a.name for a in p.arguments}
        for sig in p.signatures:
            problems += [f"{sig.signature_id}: argument {sl.argument} is not declared" for sl in sig.slots if sl.argument not in names]
        for a in p.arguments:
            typed = {sl.endpoint.type_id for sig in p.signatures for sl in sig.slots if sl.argument == a.name and sl.endpoint.type_id}
            if {t.label for t in a.observed_types} != typed:
                problems.append(f"{p.predicate_id}.{a.name}: observed types differ from its signatures")
            if a.abstraction and any(a.abstraction not in up(t) for t in typed):
                problems.append(f"{p.predicate_id}.{a.name}: {a.abstraction} is not an accepted supertype of every observed type")
        if sum(sig.occurrences for sig in p.signatures) != len({(s.at.input_id, s.at.record_id, s.at.path) for s in p.provenance.sources}) and p.signatures:
            problems.append(f"{p.predicate_id}: signature occurrences differ from its source occurrences")
    checks.append(_check("signatures", len(draft.predicates), problems))

    problems = []
    for kind, items in (("concept", draft.concepts), ("property", draft.properties), ("predicate", draft.predicates), ("edge", draft.hierarchy)):
        for x in items:
            if x.status == "accepted" and not x.provenance.seed and not strong(x.provenance.sources):
                problems.append(f"{kind} {getattr(x, kind + '_id', None) or x.edge_id}: accepted without exact or line evidence")  # type: ignore[attr-defined]
    for c in draft.constraints:
        if c.level == "observed_pattern" and c.status == "accepted":
            problems.append(f"{c.constraint_id}: an observed pattern cannot be accepted")
        if c.level == "ontology_axiom" and c.provenance.seed is None and "explicit_definition" not in c.provenance.basis and c.justification != "review_decision":
            problems.append(f"{c.constraint_id}: an axiom needs a seed, an explicit definition or a review decision")
    problems += [f"{e.enumeration_id}: closed without a seed" for e in draft.enumerations if e.closed and e.provenance.seed is None]
    checks.append(_check("evidence_and_constraints", len(draft.concepts) + len(draft.constraints), problems))

    if alignments is None:
        checks.append(_check("mapping_versions", 0, ["alignments.json not given; mappings not checked"], warn=True))
    else:
        problems = [] if alignments.revision == draft.revision else [f"alignments revision {alignments.revision} != {draft.revision}"]
        if alignments.vocabulary_version != draft.vocabulary_version:
            problems.append(f"alignments vocabulary {alignments.vocabulary_version} != {draft.vocabulary_version}")
        kinds = {
            **dict.fromkeys(concepts, "concept"), **dict.fromkeys(props, "property"), **dict.fromkeys(preds, "predicate"),
            **{e.edge_id: "hierarchy_edge" for e in draft.hierarchy},
        }
        for m in alignments.mappings:
            where = f"{m.at.input_id}:{m.at.record_id}:{m.at.path or '-'} {m.candidate_id}"
            if m.stage2_term.vocabulary_version != draft.vocabulary_version:
                problems.append(f"{where}: Stage 2 vocabulary {m.stage2_term.vocabulary_version} != {draft.vocabulary_version}")
            if m.target is not None:
                if m.target.revision != draft.revision:
                    problems.append(f"{where}: targets revision {m.target.revision}")
                if kinds.get(m.target.element_id) != m.target.element_kind:
                    problems.append(f"{where}: target {m.target.element_id} is not a draft {m.target.element_kind}")
            elif m.review != "excluded" and m.stage2_term.term_id in kinds:
                problems.append(f"{where}: deferred although {m.stage2_term.term_id} is in the draft")
            if m.at.input_id not in draft.inputs:
                problems.append(f"{where}: input {m.at.input_id} is not a draft input")
        checks.append(_check("mapping_versions", len(alignments.mappings), problems))

    if profiles is None:
        checks.append(_check("source_paths", 0, ["profiles.json not given; source occurrences not checked"], warn=True))
    else:
        known: set[tuple[str, str, str | None]] = set()
        for c in profiles.candidates:
            for o in c.observations:
                known.add((o.at.input_id, o.at.record_id, o.at.path))
                known.add((o.at.input_id, o.at.record_id, None))
        if patterns is not None:
            known |= {(o.at.input_id, o.at.record_id, None) for p in patterns.patterns for o in p.occurrences}
        lines = {i.input_id: i.source.line_count for i in profiles.inputs if i.source}
        problems = [] if sorted(draft.inputs) == sorted(i.input_id for i in profiles.inputs) else ["draft inputs differ from the profiled inputs"]
        refs = []
        for kind, items in (("concept", draft.concepts), ("property", draft.properties), ("predicate", draft.predicates),
                            ("edge", draft.hierarchy), ("enumeration", draft.enumerations), ("constraint", draft.constraints)):
            for x in items:
                refs += [(kind, s.at, s.evidence) for s in x.provenance.sources]
        refs += [("concept definition", c.definition_source, []) for c in draft.concepts if c.definition_source]
        refs += [("constraint scope", c.scope, []) for c in draft.constraints if c.scope]
        for kind, at, evidence in refs:
            if (at.input_id, at.record_id, at.path) not in known:
                problems.append(f"{kind}: {at.input_id}:{at.record_id}:{at.path or '-'} is not a profiled occurrence")
            limit = lines.get(at.input_id)
            problems += [f"{kind}: {at.input_id}:{at.record_id} cites line {e.line} beyond {limit}" for e in evidence if limit and e.line > limit]
        checks.append(_check("source_paths", len(refs), problems))

    if review is None:
        checks.append(_check("review_consistency", 0, ["review.json not given; outcomes not checked"], warn=True))
    else:
        problems = [] if review.revision == draft.revision else [f"review revision {review.revision} != {draft.revision}"]
        outcome = {r.element_id: r.outcome for r in review.entries}
        statuses = {
            **{c.concept_id: c.status for c in draft.concepts}, **{p.property_id: p.status for p in draft.properties},
            **{p.predicate_id: p.status for p in draft.predicates}, **{e.edge_id: e.status for e in draft.hierarchy},
            **{e.enumeration_id: e.status for e in draft.enumerations}, **{c.constraint_id: c.status for c in draft.constraints},
        }
        problems += [f"{i}: draft status {st} but review outcome {outcome.get(i)}" for i, st in sorted(statuses.items()) if outcome.get(i) != st]
        problems += [f"{r.element_id}: {r.outcome} but present in the draft" for r in review.entries if r.outcome in ("deferred", "rejected") and r.element_id in statuses]
        checks.append(_check("review_consistency", len(review.entries), problems))

    coverage: Counter[str] = Counter()
    if alignments is not None:
        for m in alignments.mappings:
            coverage[f"mappings_{m.review}"] += 1
        coverage["mappings"] = len(alignments.mappings)
        promotable = sum(m.promotable for m in alignments.mappings)
        deferred = coverage["mappings_deferred"]
        coverage["promotable_mappings"], coverage["promotable_mappings_in_draft"] = promotable, promotable - deferred
        if deferred:
            checks.append(_check("coverage", promotable, [f"{deferred} of {promotable} promotable occurrences map to terms outside the draft"], warn=True))
        else:
            checks.append(_check("coverage", promotable, []))
    coverage.update({f"elements_{k}": len(getattr(draft, k)) for k in ("concepts", "properties", "predicates", "hierarchy", "enumerations", "constraints")})
    return ValidationFile(
        revision=draft.revision, status="invalid" if any(c.status == "fail" for c in checks) else "valid", checks=checks,
        coverage=dict(sorted(coverage.items())),
    )
