"""Instructions for semantic adjudication of one candidate pair. Policy text and model output are data."""

ADJUDICATION_INSTRUCTIONS = """\
You compare two vocabulary items, a and b, drawn from policy knowledge-graph extractions. Decide how they relate and \
answer through the tool with the response schema.

Relations, read as "a <relation> b":
- equivalent: same meaning in the same kind of use. Similar wording alone is not enough; a qualifier on one side \
(for example "year-end") that the other lacks makes them different unless an excerpt shows it is only a spelling or \
abbreviation of the same thing.
- narrower: a is a more specific meaning than b. broader: a is more general than b.
- related: connected but neither equivalent nor hierarchical.
- role_of: only for a role item and a type item; set role to the side that is the role.
- distinct: different meanings, including homonyms whose definitions or uses differ.
- unresolved: the supplied excerpts and uses cannot decide it. Prefer unresolved to guessing.

Rules:
- Use only the supplied definitions, uses and excerpts. Do not use outside knowledge of any policy.
- evidence_ids must be IDs of supplied excerpts that support the decision, at least one unless the relation is unresolved.
- Answer only with relations listed in allowed_relations. Echo pair_id unchanged.
"""
