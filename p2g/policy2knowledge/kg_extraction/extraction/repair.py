"""Apply the single repair reply of a batch."""

import json

from pydantic import JsonValue, TypeAdapter, ValidationError

from ...schemas.kg_extraction.manifest import Discarded
from ...schemas.kg_extraction.protocol import CONTRACTS, ID_FIELDS, Correction, Drop, Item, Problem, item_id, kind_of
from ...schemas.common.source import SourceIndex
from ..validation.references import check_item, forward_reason, reference_errors
from .parsing import PARSERS


CORRECTION = TypeAdapter(Correction)


def apply_repair(
    text: str, problems: list[Problem], accepted: dict[str, Item], known: dict[str, Item],
    index: SourceIndex, first: int, last: int, discarded: list[Discarded],
) -> None:
    """Apply the single repair reply into `accepted`, item by item.

    There is no second repair, so whatever is still invalid is discarded and recorded
    rather than failing the run; lines it leaves uncovered become review issues.
    """
    raw = TypeAdapter(JsonValue).validate_json(text)
    raw = raw if isinstance(raw, dict) else {}

    def discard(name: str, reason: str) -> None:
        discarded.append(Discarded(item_id=name, phase="repair", reason=reason))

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
        if reason := forward_reason(item, last):
            discard(item_id(item), reason)
            continue
        try:
            check_item(item, {**known, **accepted}, index, first, last)
        except ValueError as error:
            discard(item_id(item), str(error))
            continue
        accepted[item_id(item)] = item
    # Removing one bad item can invalidate items that depend on it.
    while errors := {
        i: e for i, e in reference_errors({**known, **accepted}, index).items() if i in accepted
    }:
        for identifier, error in errors.items():
            del accepted[identifier]
            discard(identifier, error)
