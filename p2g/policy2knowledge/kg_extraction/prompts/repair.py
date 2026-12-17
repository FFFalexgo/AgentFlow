"""Repair-phase instruction."""

REPAIR = (
    "Fix ONLY failed_items, by problem_id: replace with a corrected item of the same "
    "kind or discard with a reason. A replacement item is one complete object of the "
    "failed item's kind with exactly that kind's fields (a failed relation is replaced "
    "by a relation, never by a rule). Use additions only for missing conditions or to "
    "cover uncovered_lines; every replaced or added item except conditions must have "
    "its first line within focus. Discard rather than guess when the item cannot be "
    "fixed. Do not re-extract the batch."
)
