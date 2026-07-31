# Future Ideas

These are possible directions, not committed implementation plans. Revisit them after the executor architecture is stable.

- Consider making Pydantic models the source of truth for structured graph, overlay, history, and runtime-result contracts.
- Consider generating published JSON Schemas from those models for non-Python consumers.
- Keep `memory.md` as Markdown unless a later design requires structured memory.
- Preserve schema compatibility, stable validation issues, and reproducible graph hashes in any future migration.
