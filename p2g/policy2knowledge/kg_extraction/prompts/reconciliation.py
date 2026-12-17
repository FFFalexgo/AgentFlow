"""Reconciliation-phase instruction."""

RECONCILE = (
    "Review the entire source against known_items. Return ONLY new or changed items "
    "in upsert (same ID = replace) and explicit discards with reasons, e.g. for "
    "duplicates, missed qualifiers, forward references or relations between distant "
    "items. Check that every check has a conditional relation for each branch (to a "
    "stated rule or an inferred rule), that each rule's condition holds only the "
    "decision directly before it, that every definition a check or condition compares "
    "against has a defines relation and every context item has context relations to "
    "the rules it informs, including items extracted after it, and that sections "
    "repeating the same steps (e.g. one per option) have the same relations and "
    "conditions in each copy. Also check that entities, claims and bundles are consistent "
    "across the whole source: a later mention of an entity is added by upserting that "
    "entity with all its evidence, and a bundle reflects every alternative or exception "
    "the source states. Return empty lists if nothing needs to change."
)
