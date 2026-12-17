"""Apply the reconciliation patch to the accepted items."""

from ...schemas.kg_extraction.condition import Condition
from ...schemas.kg_extraction.manifest import Discarded
from ...schemas.kg_extraction.protocol import (
    CONTRACTS, RELATIONS, Item, Patch, ProposedOrderedRelation, ProposedParallelGroup, ProposedRule, endpoints,
    item_id, kind_of,
)
from ...schemas.kg_extraction.rule import is_inferred
from ...schemas.common.source import SourceIndex
from ..validation.references import check_item, proposal_registry, reference_errors, uncovered_issues, uncovered_lines
from ..validation.semantic import used_conditions


def apply_patch(items: dict[str, Item], patch: Patch, index: SourceIndex, discarded: list[Discarded]) -> dict[str, Item]:
    """Return the items after the patch; raise ValueError when the patch leaves them invalid."""
    items = dict(items)
    for discard in patch.discard:
        if discard.item_id not in items:
            raise ValueError(f"Reconciliation discards unknown item {discard.item_id}")
        del items[discard.item_id]
        discarded.append(Discarded(item_id=discard.item_id, phase="reconcile", reason=discard.reason))
    upserts = [item for kind in CONTRACTS for item in getattr(patch.upsert, kind)]
    if len({item_id(i) for i in upserts}) != len(upserts):
        raise ValueError("Reconciliation upserts repeat an ID")
    for item in upserts:
        identifier = item_id(item)
        if identifier in items and kind_of(items[identifier]) != kind_of(item):
            raise ValueError(f"Reconciliation cannot change the kind of {identifier}")
        check_item(item, {i: v for i, v in items.items() if i != identifier}, index, 1, len(index.lines))
        items[identifier] = item
    # A relation to a discarded item has lost its meaning; a parallel group only needs 2 members.
    gone_ids = {d.item_id for d in patch.discard}
    for identifier, item in list(items.items()):
        gone = [i for i in endpoints(item) if i in gone_ids] if isinstance(item, RELATIONS) else []
        if not gone:
            continue
        if isinstance(item, ProposedParallelGroup) and len(item.members) - len(gone) >= 2:
            items[identifier] = item.model_copy(update={"members": [m for m in item.members if m not in gone_ids]})
        else:
            del items[identifier]
            discarded.append(Discarded(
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
            discarded.append(Discarded(
                item_id=identifier, phase="reconcile", reason="No conditional relation leads to this inferred rule",
            ))
    # Conditions no rule references (never used, or orphaned by a discard) carry no meaning.
    used = used_conditions(proposal_registry(items))
    items = {i: item for i, item in items.items() if not isinstance(item, Condition) or i in used}
    errors = reference_errors(items, index)
    if errors:
        raise ValueError(f"Reconciliation left invalid items: {errors}")
    items.update(uncovered_issues(uncovered_lines(items.values(), index, 1, len(index.lines))))
    return items
