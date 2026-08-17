# 02 — Semantic Decomposition

Go directly from reviewed Policy segments to a complete source-item ledger and executable nodes.

## Source items

Split every segment into atomic substantive statements: actions, conditions, exceptions, thresholds, definitions, constants, external references, and terminal outcomes. Store the exact source text without rewriting it.

Every item gets exactly one disposition:

| Disposition | Meaning | Lowering |
| --- | --- | --- |
| `node` | Requires acquisition, transformation, or routing decision at runtime | One or more executable nodes cite it and quote it verbatim |
| `info` | Non-executable definition, constant, table, exception, or shared rule needed by executable nodes | Record all `consuming_node_ids`; quote it verbatim in every consumer prompt |
| `descriptive` | Background or rationale that changes no execution behavior | Traceability only |
| `excluded` | Non-substantive or out of scope | Record `disposition_reason` |

An Info item is not emitted as a graph node and adds no runtime dependency or model call. It is authoring structure used to make consuming executable nodes self-contained. If an item performs work, it is `node`, not `info`.

## Executable nodes

Classify by the primary successful result:

- `observe`: acquire facts or evidence, including human input.
- `process`: transform, calculate, populate, consolidate, or record a non-routing finding.
- `decide`: select a bounded Policy outcome that changes control flow.

Every target node cites at least one source item. Every `node` item is cited by at least one target node. The exact text of every cited item must occur in that node's prompt. Preserve conditions, exceptions, thresholds, calculations, scripts, system names, references, and termination behavior.

## Cross-segment information

When a later clause defines information an earlier or later executable node needs, mark the clause as `info` and name each consuming node. Compilation verifies that every consumer exists and contains the exact Info text. Runtime ordering must not be used to transport static Policy text.

Dynamic case values discovered during execution are different: producing nodes return them through `state_updates`, and the executor injects the current runtime state into later node prompts. Keys remain dynamic; P2G does not predeclare a global memory schema.

## Review

Re-read the Policy and verify:

- every substantive item has one disposition;
- every node and Info consumer contains its governing source text verbatim;
- every node is source-grounded; and
- no customary or inferred step was added.

For unresolved source ambiguity, unsupported cycles, genuine concurrency, or topology that cannot be represented faithfully, stop and report the blocker without authoring or compiling a package.
