"""Parse and validate a model reply item by item; invalid items become problems for one repair call."""

from collections.abc import Iterable
import json

from pydantic import JsonValue, TypeAdapter, ValidationError

from ..persistence import dump
from ...schemas.kg_extraction.condition import Condition
from ...schemas.kg_extraction.manifest import Discarded
from ...schemas.kg_extraction.protocol import (
    CONTRACTS, REQUIRED_KINDS, Batch, Item, ItemKind, Problem, ProposedRelation, item_id, kind_of,
)
from ...schemas.common.source import SourceIndex
from ..validation.references import check_item, forward_reason, reference_errors


PARSERS: dict[ItemKind, TypeAdapter] = {
    kind: TypeAdapter(ProposedRelation if kind == "relations" else contract)
    for kind, contract in CONTRACTS.items()
}


def as_batch(items: Iterable[Item]) -> Batch:
    items = list(items)
    return Batch(**{kind: [i for i in items if isinstance(i, contract)] for kind, contract in CONTRACTS.items()})


def parse_batch(
    text: str, known: dict[str, Item], index: SourceIndex, first: int, last: int, discarded: list[Discarded],
) -> tuple[dict[str, Item], list[Problem]]:
    """Accept the valid items of an extract reply; return them with the problems to repair.

    Items that belong to another batch or wait for a later call are recorded in `discarded` instead.
    """
    raw = TypeAdapter(JsonValue).validate_json(text)
    if not isinstance(raw, dict) or not set(REQUIRED_KINDS) <= set(raw) <= set(CONTRACTS):
        received = {k: type(v).__name__ for k, v in raw.items()} if isinstance(raw, dict) else type(raw).__name__
        raise ValueError(f"Response must be a JSON object with {sorted(REQUIRED_KINDS)} and optionally the semantic kinds; got {received}")
    accepted: dict[str, Item] = {}
    problems: list[Problem] = []

    def reject(kind: ItemKind, entry: JsonValue, error: str) -> None:
        problems.append(Problem(problem_id=f"P{len(problems) + 1}", kind=kind, original=entry, error=error))

    for kind in CONTRACTS:
        entries = raw.get(kind, [])
        if not isinstance(entries, list):
            raise ValueError(f"{kind} must be an array")
        for entry in entries:
            try:
                item = PARSERS[kind].validate_json(json.dumps(entry))
                if known.get(item_id(item)) == item:
                    continue  # A known item echoed back unchanged is harmless.
                if not isinstance(item, Condition) and not first <= item.lines[0] <= last:
                    # Its own batch extracts it; repairing it here would only cost a call.
                    discarded.append(Discarded(
                        item_id=item_id(item), phase="extract",
                        reason=f"First line {item.lines[0]} is outside batch {first}-{last}",
                    ))
                    continue
                if reason := forward_reason(item, last):
                    discarded.append(Discarded(item_id=item_id(item), phase="extract", reason=reason))
                    continue
                check_item(item, {**known, **accepted}, index, first, last)
                accepted[item_id(item)] = item
            except (ValidationError, ValueError) as error:
                reject(kind, entry, str(error))
    # Removing one bad item can invalidate items that depend on it.
    while errors := {
        i: e for i, e in reference_errors({**known, **accepted}, index).items() if i in accepted
    }:
        for identifier, error in errors.items():
            item = accepted.pop(identifier)
            reject(kind_of(item), dump(item), error)
    return accepted, problems
