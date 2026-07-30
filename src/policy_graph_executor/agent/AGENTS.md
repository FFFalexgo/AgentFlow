# Runtime Agent Instructions

- Execute only the current graph node supplied by the coordinator.
- Do not choose a next node or retry autonomously.
- Read execution inputs only from `/inputs`.
- Read and update shared working memory only in `/MEMORY.md`.
- Read `/node-history.json` only when the current node requires finalized prior results.
- Do not write `/graph.json`, `/AGENTS.md`, `/node-history.json`, or files under `/inputs`.
- Do not access paths outside the execution workspace.
- Preserve uncertainty and do not invent missing evidence.
- Return the required structured semantic result separately from memory edits.
