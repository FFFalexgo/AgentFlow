"""Batch extraction, one targeted repair per batch, one reconciliation, and result files."""

from collections.abc import Callable, Iterable
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

from pydantic import BaseModel, JsonValue, TypeAdapter, ValidationError

from .models import (
    SCHEMA_VERSION, SOURCE_KINDS, Call, Condition, Discarded, Failure, Information, Issue,
    OriginalLines, Relation, Result, Rule, RunManifest, condition_ids, is_inferred, rename_conditions,
)
from .protocol import (
    INSTRUCTIONS, PHASE_INSTRUCTIONS, PROTOCOL_VERSION, RELATIONS, Batch, Correction, Drop, Item, ItemKind,
    LineRange, NumberedLine, Patch, Problem, ProposedInformation, ProposedInformationRelation,
    ProposedIssue, ProposedOrderedRelation, ProposedParallelGroup, ProposedRelation, ProposedRule,
    Repair, Reply, Request, endpoints,
)
from .source import SourceIndex, index_source


Sender = Callable[[Request], Reply]
CONTRACTS: dict[ItemKind, type[BaseModel] | tuple[type[BaseModel], ...]] = {
    "conditions": Condition, "rules": ProposedRule,
    "information": ProposedInformation, "issues": ProposedIssue, "relations": RELATIONS,
}
PARSERS: dict[ItemKind, TypeAdapter] = {
    kind: TypeAdapter(ProposedRelation if kind == "relations" else contract)
    for kind, contract in CONTRACTS.items()
}
ID_FIELDS: dict[ItemKind, str] = {
    "conditions": "condition_id", "rules": "rule_id",
    "information": "information_id", "issues": "issue_id", "relations": "relation_id",
}
OUTPUT_RELATION = TypeAdapter(Relation)
CORRECTION = TypeAdapter(Correction)


def kind_of(item: Item) -> ItemKind:
    return next(kind for kind, contract in CONTRACTS.items() if isinstance(item, contract))


def item_id(item: Item) -> str:
    return getattr(item, ID_FIELDS[kind_of(item)])


def as_batch(items: Iterable[Item]) -> Batch:
    items = list(items)
    return Batch(**{kind: [i for i in items if isinstance(i, contract)] for kind, contract in CONTRACTS.items()})


def dump(item: BaseModel) -> JsonValue:
    return item.model_dump(mode="json", by_alias=True)


def line_of(identifier: str) -> int:
    """Source line encoded in a rule or information ID, e.g. R_L0012_01 -> 12."""
    return int(identifier.split("_")[1][1:])


def on_cycle(edges: dict[str, tuple[str, str]]) -> list[str]:
    """IDs of the edges that lie on a directed cycle."""
    graph: dict[str, set[str]] = {}
    for start, end in edges.values():
        graph.setdefault(start, set()).add(end)

    def reaches(start: str, goal: str) -> bool:
        seen: set[str] = set()
        stack = [start]
        while stack:
            node = stack.pop()
            if node == goal:
                return True
            if node not in seen:
                seen.add(node)
                stack.extend(graph.get(node, ()))
        return False

    return [identifier for identifier, (start, end) in edges.items() if reaches(end, start)]


def relation_errors(items: dict[str, Item]) -> dict[str, str]:
    """Checks between relations: duplicates, contradictions and cycles.

    Each error is charged to the later item in `items`, so a new item is repaired rather
    than an accepted one.
    """
    position = {identifier: n for n, identifier in enumerate(items)}
    relations = [(i, r) for i, r in items.items() if isinstance(r, RELATIONS)]
    ordered = {i: r for i, r in relations if isinstance(r, ProposedOrderedRelation)}
    errors: dict[str, str] = {}
    seen: dict[tuple[str, ...], str] = {}
    for identifier, relation in relations:
        key = (relation.type, *sorted(relation.members)) if isinstance(relation, ProposedParallelGroup) \
            else (relation.type, relation.from_, relation.to)
        if key in seen:
            errors[identifier] = f"Repeats relation {seen[key]}"
        else:
            seen[key] = identifier
    pairs: dict[tuple[str, str], str] = {}
    for identifier, relation in ordered.items():
        other = pairs.setdefault((relation.from_, relation.to), identifier)
        if ordered[other].type != relation.type:
            errors.setdefault(identifier, f"{relation.from_} -> {relation.to} is both sequential and conditional (see {other})")
    for group_id, group in relations:
        if not isinstance(group, ProposedParallelGroup):
            continue
        for identifier, relation in ordered.items():
            if {relation.from_, relation.to} <= set(group.members):
                later = max(group_id, identifier, key=position.__getitem__)
                errors.setdefault(later, f"{identifier} orders members of parallel group {group_id}")
    for edges in (
        {i: (r.from_, r.to) for i, r in ordered.items()},
        {i: (r.from_, r.to) for i, r in relations if isinstance(r, ProposedInformationRelation) and r.to.startswith("I_")},
    ):
        cycle = on_cycle(edges)
        for identifier in cycle:
            errors.setdefault(identifier, f"Relations {cycle} form a cycle")
    return errors


class Extractor:
    """Sends one extract call per batch, at most one repair per batch and one reconcile call."""

    def __init__(self, index: SourceIndex, send: Sender, batch_size: int = 40):
        if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size < 1:
            raise ValueError("batch_size must be a positive integer")
        self.index = index
        self.send = send
        self.batch_size = batch_size
        self.items: dict[str, Item] = {}
        self.discarded: list[Discarded] = []
        self.stage = "start"

    def run(self) -> Result:
        total = len(self.index.lines)
        for first in range(1, total + 1, self.batch_size):
            self._extract(first, min(first + self.batch_size - 1, total))
        self._reconcile()
        return self.result()

    def _ask(
        self, phase: str, contract: type[BaseModel], known: Iterable[Item],
        focus: LineRange | None = None, failed: list[Problem] | None = None,
        uncovered: list[int] | None = None,
    ) -> str:
        request = Request(
            phase=phase, instructions=INSTRUCTIONS + "\n\n" + PHASE_INSTRUCTIONS[phase],
            source_lines=[NumberedLine(line=line.number, text=line.text) for line in self.index.lines],
            outline=self.index.outline, units=self.index.units, focus=focus,
            known_items=as_batch(known), failed_items=failed or [],
            uncovered_lines=uncovered or [], response_schema=contract.model_json_schema(),
        )
        def send() -> str:
            reply = self.send(request)
            if reply.error:
                raise RuntimeError(reply.error)
            return reply.text

        def has_fields(text: str) -> bool:
            try:
                raw = json.loads(text)
            except json.JSONDecodeError:
                return False
            return isinstance(raw, dict) and set(raw) == set(contract.model_fields)

        # A reply without the contract's top-level fields (e.g. a near-empty placeholder
        # object) holds nothing to parse or repair, so the same request is sent once more.
        text = send()
        return text if has_fields(text) else send()

    def _check(self, item: Item, others: dict[str, Item], first: int, last: int) -> None:
        identifier = item_id(item)
        if identifier in others:
            raise ValueError(f"Duplicate ID {identifier}")
        if isinstance(item, Condition):
            return
        if any(not 1 <= n <= len(self.index.lines) for n in item.lines):
            raise ValueError(f"{identifier} cites a line outside 1-{len(self.index.lines)}")
        if not any(self.index.lines[n - 1].text.strip() for n in item.lines):
            raise ValueError(f"{identifier} cites only blank lines")
        if not first <= item.lines[0] <= last:
            raise ValueError(f"{identifier} first line {item.lines[0]} must lie within {first}-{last}")

    @staticmethod
    def _reference_errors(items: dict[str, Item]) -> dict[str, str]:
        conditions = {i for i, item in items.items() if isinstance(item, Condition)}
        errors: dict[str, str] = {}
        for identifier, item in items.items():
            if isinstance(item, ProposedRule):
                missing = sorted(set(condition_ids(item.condition)) - conditions)
                if missing:
                    errors[identifier] = f"Rule references unknown condition IDs {missing}"
            elif isinstance(item, ProposedIssue):
                missing = sorted(i for i in item.item_ids if i not in items)
                if missing:
                    errors[identifier] = f"Issue references unknown item IDs {missing}"
            elif isinstance(item, RELATIONS):
                missing = sorted(i for i in endpoints(item) if i not in items)
                if missing:
                    errors[identifier] = f"Relation references unknown item IDs {missing}"
                    continue
                inferred = [i for i in endpoints(item) if is_inferred(i)]
                gate = isinstance(item, ProposedOrderedRelation) and item.type == "conditional"
                if inferred and not (gate and inferred == [item.to]):
                    errors[identifier] = f"{inferred[0]} is an inferred rule: only a conditional relation may lead to it, and no relation may leave it"
                    continue
                if isinstance(item, ProposedInformationRelation):
                    source = items[item.from_]
                    allowed = SOURCE_KINDS[item.type]
                    if isinstance(source, ProposedInformation) and source.kind not in allowed:
                        errors[identifier] = f"{item.type} must start at {' or '.join(allowed)} information; {item.from_} is {source.kind}"
                elif isinstance(item, ProposedOrderedRelation) and item.via_condition is not None:
                    target = items[item.to]
                    if isinstance(target, ProposedRule) and item.via_condition not in condition_ids(target.condition):
                        errors[identifier] = f"via_condition {item.via_condition} is not in the condition of {item.to}"
                    elif isinstance(target, ProposedRule) and item.branch != target.branch:
                        errors[identifier] = f"branch {item.branch} does not match the branch {target.branch} of {item.to}"
        for identifier, error in relation_errors(items).items():
            errors.setdefault(identifier, error)
        return errors

    @staticmethod
    def _forward(item: Item, last: int) -> str | None:
        """Why a relation must wait for a later call, or None."""
        if not isinstance(item, RELATIONS):
            return None
        later = [i for i in endpoints(item) if line_of(i) > last]
        return f"Links item(s) {later} after line {last}; a later call may add it" if later else None

    def _uncovered(self, items: Iterable[Item], first: int, last: int) -> list[int]:
        covered = {
            n for item in items
            if isinstance(item, (ProposedRule, ProposedInformation, ProposedIssue)) for n in item.lines
        }
        return [
            n for n in range(first, last + 1)
            if n not in covered and not self.index.is_structural(n)
        ]

    @staticmethod
    def _uncovered_issues(lines: list[int]) -> dict[str, Item]:
        """Lines still unaccounted for after the model's last chance become review issues."""
        issues = [
            ProposedIssue(
                issue_id=f"Q_L{n:04d}_00", kind="uncovered", item_ids=[], lines=[n],
                description="No extracted item cites this line; check whether it holds rule content.",
            )
            for n in lines
        ]
        return {issue.issue_id: issue for issue in issues}

    def _parse_batch(self, text: str, first: int, last: int) -> tuple[dict[str, Item], list[Problem]]:
        raw = TypeAdapter(JsonValue).validate_json(text)
        if not isinstance(raw, dict) or set(raw) != set(CONTRACTS):
            received = {k: type(v).__name__ for k, v in raw.items()} if isinstance(raw, dict) else type(raw).__name__
            raise ValueError(f"Response must be a JSON object with exactly {sorted(CONTRACTS)}; got {received}")
        accepted: dict[str, Item] = {}
        problems: list[Problem] = []

        def reject(kind: ItemKind, entry: JsonValue, error: str) -> None:
            problems.append(Problem(problem_id=f"P{len(problems) + 1}", kind=kind, original=entry, error=error))

        for kind in CONTRACTS:
            entries = raw[kind]
            if not isinstance(entries, list):
                raise ValueError(f"{kind} must be an array")
            for entry in entries:
                try:
                    item = PARSERS[kind].validate_json(json.dumps(entry))
                    if self.items.get(item_id(item)) == item:
                        continue  # A known item echoed back unchanged is harmless.
                    if not isinstance(item, Condition) and not first <= item.lines[0] <= last:
                        # Its own batch extracts it; repairing it here would only cost a call.
                        self.discarded.append(Discarded(
                            item_id=item_id(item), phase="extract",
                            reason=f"First line {item.lines[0]} is outside batch {first}-{last}",
                        ))
                        continue
                    if reason := self._forward(item, last):
                        self.discarded.append(Discarded(item_id=item_id(item), phase="extract", reason=reason))
                        continue
                    self._check(item, {**self.items, **accepted}, first, last)
                    accepted[item_id(item)] = item
                except (ValidationError, ValueError) as error:
                    reject(kind, entry, str(error))
        # Removing one bad item can invalidate items that depend on it.
        while errors := {
            i: e for i, e in self._reference_errors({**self.items, **accepted}).items() if i in accepted
        }:
            for identifier, error in errors.items():
                item = accepted.pop(identifier)
                reject(kind_of(item), dump(item), error)
        return accepted, problems

    def _extract(self, first: int, last: int) -> None:
        focus = LineRange(start_line=first, end_line=last)
        self.stage = f"extract:{first}-{last}"
        accepted, problems = self._parse_batch(
            self._ask("extract", Batch, self.items.values(), focus), first, last,
        )
        uncovered = self._uncovered([*self.items.values(), *accepted.values()], first, last)
        if problems or uncovered:
            self.stage = f"repair:{first}-{last}"
            self._repair(
                self._ask("repair", Repair, [*self.items.values(), *accepted.values()], focus, problems, uncovered),
                problems, accepted, first, last,
            )
            accepted.update(self._uncovered_issues(
                self._uncovered([*self.items.values(), *accepted.values()], first, last),
            ))
        self.items.update(accepted)

    def _repair(self, text: str, problems: list[Problem], accepted: dict[str, Item], first: int, last: int) -> None:
        """Apply the single repair reply into `accepted`, item by item.

        There is no second repair, so whatever is still invalid is discarded and recorded
        rather than failing the run; lines it leaves uncovered become review issues.
        """
        raw = TypeAdapter(JsonValue).validate_json(text)
        raw = raw if isinstance(raw, dict) else {}

        def discard(name: str, reason: str) -> None:
            self.discarded.append(Discarded(item_id=name, phase="repair", reason=reason))

        def name_of(entry: JsonValue, field: str, fallback: str) -> str:
            name = entry.get(field) if isinstance(entry, dict) else None
            return name if isinstance(name, str) and name.strip() else fallback

        def summary(error: Exception) -> str:
            return str(error).splitlines()[0]

        expected = {problem.problem_id: problem for problem in problems}
        answered: set[str] = set()
        invalid: dict[str, str] = {}
        candidates: list[Item] = []
        corrections = raw.get("corrections")
        for entry in corrections if isinstance(corrections, list) else []:
            problem_id = entry.get("problem_id") if isinstance(entry, dict) else None
            if problem_id not in expected or problem_id in answered:
                continue  # Unknown or repeated problem IDs are ignored; the first valid answer wins.
            problem = expected[problem_id]
            try:
                correction = CORRECTION.validate_json(json.dumps(entry))
            except ValidationError as error:
                invalid.setdefault(problem_id, f"Repair returned an invalid correction: {summary(error)}")
                continue
            answered.add(problem_id)
            name = name_of(problem.original, ID_FIELDS[problem.kind], problem_id)
            if isinstance(correction, Drop):
                discard(name, correction.reason)
            elif kind_of(correction.item) != problem.kind:
                discard(name, f"Repair replaced it with an item of kind {kind_of(correction.item)}, not {problem.kind}")
            else:
                candidates.append(correction.item)
        for problem_id, problem in expected.items():
            if problem_id not in answered:
                reason = invalid.get(problem_id, "Repair returned no correction")
                discard(name_of(problem.original, ID_FIELDS[problem.kind], problem_id), f"{reason}; original error: {problem.error}")
        additions = raw.get("additions")
        for kind in CONTRACTS:
            entries = additions.get(kind) if isinstance(additions, dict) else None
            for entry in entries if isinstance(entries, list) else []:
                try:
                    candidates.append(PARSERS[kind].validate_json(json.dumps(entry)))
                except ValidationError as error:
                    discard(name_of(entry, ID_FIELDS[kind], f"additions.{kind}"), f"Invalid addition: {summary(error)}")
        for item in candidates:
            if reason := self._forward(item, last):
                discard(item_id(item), reason)
                continue
            try:
                self._check(item, {**self.items, **accepted}, first, last)
            except ValueError as error:
                discard(item_id(item), str(error))
                continue
            accepted[item_id(item)] = item
        # Removing one bad item can invalidate items that depend on it.
        while errors := {
            i: e for i, e in self._reference_errors({**self.items, **accepted}).items() if i in accepted
        }:
            for identifier, error in errors.items():
                del accepted[identifier]
                discard(identifier, error)

    def _reconcile(self) -> None:
        self.stage = "reconcile"
        patch = Patch.model_validate_json(self._ask("reconcile", Patch, self.items.values()))
        items = dict(self.items)
        for discard in patch.discard:
            if discard.item_id not in items:
                raise ValueError(f"Reconciliation discards unknown item {discard.item_id}")
            del items[discard.item_id]
            self.discarded.append(Discarded(item_id=discard.item_id, phase="reconcile", reason=discard.reason))
        upserts = [item for kind in CONTRACTS for item in getattr(patch.upsert, kind)]
        if len({item_id(i) for i in upserts}) != len(upserts):
            raise ValueError("Reconciliation upserts repeat an ID")
        for item in upserts:
            identifier = item_id(item)
            if identifier in items and kind_of(items[identifier]) != kind_of(item):
                raise ValueError(f"Reconciliation cannot change the kind of {identifier}")
            self._check(item, {i: v for i, v in items.items() if i != identifier}, 1, len(self.index.lines))
            items[identifier] = item
        # A relation to a discarded item has lost its meaning; a parallel group only needs 2 members.
        discarded = {d.item_id for d in patch.discard}
        for identifier, item in list(items.items()):
            gone = [i for i in endpoints(item) if i in discarded] if isinstance(item, RELATIONS) else []
            if not gone:
                continue
            if isinstance(item, ProposedParallelGroup) and len(item.members) - len(gone) >= 2:
                items[identifier] = item.model_copy(update={"members": [m for m in item.members if m not in discarded]})
            else:
                del items[identifier]
                self.discarded.append(Discarded(
                    item_id=identifier, phase="reconcile", reason=f"Links discarded item(s) {gone}",
                ))
        # An inferred rule only fills a branch of a check; without a conditional leading to it, it means nothing.
        reached = {
            item.to for item in items.values()
            if isinstance(item, ProposedOrderedRelation) and item.type == "conditional"
        }
        for identifier in [i for i, item in items.items() if isinstance(item, ProposedRule) and is_inferred(i)]:
            if identifier not in reached:
                del items[identifier]
                self.discarded.append(Discarded(
                    item_id=identifier, phase="reconcile", reason="No conditional relation leads to this inferred rule",
                ))
        # Conditions no rule references (never used, or orphaned by a discard) carry no meaning.
        used = {c for item in items.values() if isinstance(item, ProposedRule) for c in condition_ids(item.condition)}
        items = {i: item for i, item in items.items() if not isinstance(item, Condition) or i in used}
        errors = self._reference_errors(items)
        if errors:
            raise ValueError(f"Reconciliation left invalid items: {errors}")
        items.update(self._uncovered_issues(self._uncovered(items.values(), 1, len(self.index.lines))))
        self.items = items

    def _original(self, lines: list[int]) -> OriginalLines:
        return {
            str(n): self.index.lines[n - 1].text
            for n in sorted(set(lines)) if self.index.lines[n - 1].text.strip()
        }

    def _relation(self, relation: Item, renamed: dict[str, str]) -> Relation:
        data = relation.model_dump(mode="json", by_alias=True, exclude={"lines"}, exclude_none=True)
        if "via_condition" in data:
            data["via_condition"] = renamed.get(data["via_condition"], data["via_condition"])
        return OUTPUT_RELATION.validate_python({**data, "original_line": self._original(relation.lines)})

    def result(self) -> Result:
        """Merge duplicate conditions and convert line citations into original text."""
        self.stage = "result"
        conditions = sorted(
            (i for i in self.items.values() if isinstance(i, Condition)), key=lambda c: c.condition_id,
        )
        canonical: dict[tuple[str, str, str], Condition] = {}
        renamed: dict[str, str] = {}
        for condition in conditions:
            kept = canonical.setdefault(condition.key(), condition)
            if kept is not condition:
                renamed[condition.condition_id] = kept.condition_id
        rules = [i for i in self.items.values() if isinstance(i, ProposedRule)]
        information = [i for i in self.items.values() if isinstance(i, ProposedInformation)]
        issues = [i for i in self.items.values() if isinstance(i, ProposedIssue)]
        relations = [i for i in self.items.values() if isinstance(i, RELATIONS)]
        return Result(
            rules=[
                Rule(
                    rule_id=r.rule_id, original_line=self._original(r.lines),
                    condition=rename_conditions(r.condition, renamed), branch=r.branch, action=r.action,
                )
                for r in sorted(rules, key=lambda r: (r.lines[0], r.rule_id))
            ],
            conditions=list(canonical.values()),
            information=[
                Information(
                    information_id=i.information_id, kind=i.kind, text=i.text,
                    original_line=self._original(i.lines),
                )
                for i in sorted(information, key=lambda i: (i.lines[0], i.information_id))
            ],
            issues=[
                Issue(
                    issue_id=i.issue_id, kind=i.kind, description=i.description,
                    item_ids=i.item_ids, original_line=self._original(i.lines),
                )
                for i in sorted(issues, key=lambda i: (i.lines[0], i.issue_id))
            ],
            relations=[
                self._relation(r, renamed)
                for r in sorted(relations, key=lambda r: (r.lines[0], r.relation_id))
            ],
        )


def write_json(path: Path, value: object) -> None:
    """Write JSON through a same-directory atomic replacement."""
    payload = value.model_dump(mode="json", by_alias=True) if isinstance(value, BaseModel) else value
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def write_result(output: Path, result: Result) -> None:
    for name, field in (
        ("atomic-rules", "rules"), ("conditions", "conditions"),
        ("information", "information"), ("issues", "issues"),
    ):
        write_json(output / f"{name}.json", {
            "schema_version": SCHEMA_VERSION,
            # A rule without a condition has no branch; omit it rather than writing null.
            field: [
                item.model_dump(mode="json", by_alias=True, exclude={"branch"})
                if isinstance(item, Rule) and item.branch is None else dump(item)
                for item in getattr(result, field)
            ],
        })
    # Omit an absent via_condition rather than writing null.
    write_json(output / "relations.json", {
        "schema_version": SCHEMA_VERSION,
        "relations": [r.model_dump(mode="json", by_alias=True, exclude_none=True) for r in result.relations],
    })


def code_version() -> str:
    digest = hashlib.sha256()
    for path in sorted(Path(__file__).parent.glob("*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return "sha256:" + digest.hexdigest()


def _total(values: list[int | None] | list[float | None]) -> float | int | None:
    return None if any(v is None for v in values) else sum(v for v in values if v is not None)


def run(
    source: Path, output: Path, send: Sender, *,
    model: str, settings: dict[str, str | int | float | bool | None], batch_size: int = 40,
) -> Result:
    """Extract rules from one Markdown policy into a new output directory.

    Writes atomic-rules.json, conditions.json, information.json, issues.json and
    relations.json on success, and run-manifest.json always. A failed run writes only
    the manifest.
    """
    output.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    manifest = RunManifest(
        status="running", code_version=code_version(),
        started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"), elapsed_seconds=0,
        source=None, model=model,
        settings={**settings, "batch_size": batch_size, "protocol_version": PROTOCOL_VERSION},
        counts={}, input_tokens=None, output_tokens=None, cost_usd=None,
        calls=[], discarded=[], failures=[],
    )
    extractor: Extractor | None = None

    def save() -> None:
        manifest.elapsed_seconds = round(time.monotonic() - started, 3)
        manifest.input_tokens = _total([c.input_tokens for c in manifest.calls])
        manifest.output_tokens = _total([c.output_tokens for c in manifest.calls])
        manifest.cost_usd = _total([c.cost_usd for c in manifest.calls])
        if extractor is not None:
            manifest.discarded = list(extractor.discarded)
        write_json(output / "run-manifest.json", manifest)

    def recorded_send(request: Request) -> Reply:
        began = time.monotonic()
        reply = send(request)
        focus = request.focus
        manifest.calls.append(Call(
            phase=request.phase, lines=f"{focus.start_line}-{focus.end_line}" if focus else None,
            seconds=round(time.monotonic() - began, 3), input_tokens=reply.input_tokens,
            output_tokens=reply.output_tokens, cost_usd=reply.cost_usd,
        ))
        save()
        return reply

    completed = False
    save()
    try:
        index = index_source(source)
        manifest.source = index.manifest
        extractor = Extractor(index, recorded_send, batch_size)
        result = extractor.run()
        write_result(output, result)
        manifest.counts = {
            name: len(getattr(result, name)) for name in ("rules", "conditions", "information", "issues", "relations")
        }
        manifest.status = "completed"
        completed = True
        return result
    finally:
        if not completed:
            error = sys.exception()
            manifest.status = "failed"
            manifest.failures.append(Failure(
                stage=extractor.stage if extractor else "source",
                error_type=type(error).__name__, message=str(error),
            ))
        save()
