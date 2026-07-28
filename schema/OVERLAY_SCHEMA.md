# Policy Workflow Graph Overlay Schema

## Purpose

An overlay is a human-owned, human-edited artifact that adds approved
instructions and bindings to one exact policy graph without modifying the
source graph file.

The overlay supports:

- graph-wide human guidance;
- node-specific execution guidance;
- node-specific result guidance;
- additional policy references;
- additional immutable knowledge references;
- additional node-specific skills; and
- human annotations for review and governance.

The overlay is additive. It cannot delete or replace graph nodes, change
topology, redefine state keys, alter reads or writes, change a node category,
or override operational control behavior.

This boundary allows policy owners to supply human judgment while keeping the
graph’s topology and data contracts deterministic and independently
validatable.

## Ownership model

The overlay is owned by the named human policy owner. Automated graph
generation and execution systems treat it as read-only input.

```text
approved graph ─────┐
                    ├── overlay application ──> effective execution view
approved overlay ───┘
```

The source graph remains unchanged. The application process creates a resolved
execution view or derived artifact and records the graph hash, overlay hash,
and effective-result hash for auditing.

## Root object

```json
{
  "overlay_metadata": {},
  "graph_guidance": "...",
  "nodes": {}
}
```

| Key | Type | Required | Design role |
| --- | --- | --- | --- |
| `overlay_metadata` | object | yes | Identifies, owns, versions, and binds the overlay to an exact graph |
| `graph_guidance` | string | no | Human instruction appended to every node prompt |
| `nodes` | map | yes | Additions for the graph nodes explicitly touched by the human owner |

The root object is closed. Unsupported keys are rejected rather than silently
ignored.

## `overlay_metadata`

| Key | Meaning and use |
| --- | --- |
| `overlay_id` | Stable identity shared by versions of the same human-owned overlay |
| `overlay_version` | Version of the overlay content |
| `schema_version` | Version of the overlay structural schema |
| `target_graph` | Exact graph identity and hash to which the overlay may be applied |
| `owner` | Human authority responsible for the overlay |
| `authored_at` | Timestamp of initial authorship |
| `updated_at` | Timestamp of the current overlay content |
| `lifecycle_status` | `authored`, `reviewed`, `approved`, or `retired` |
| `change_reason` | Human explanation of the business need addressed by the overlay |

Only an overlay with `lifecycle_status: approved` is eligible for production
execution.

### Overlay version

`overlay_version` identifies the human-authored content independently from the
graph version. Editing guidance, bindings, ownership, or annotations requires a
new overlay version and renewed validation.

### Change reason

`change_reason` is required because the overlay introduces human-owned
execution semantics. It provides a direct answer to why the additional
instructions or resources exist.

## `target_graph`

`target_graph` prevents an overlay from drifting onto a graph it was not
reviewed against.

| Key | Meaning and use |
| --- | --- |
| `graph_id` | Must equal the target graph’s `graph_metadata.graph_id` |
| `graph_version` | Must equal the target graph version |
| `graph_hash` | SHA-256 digest of the canonical target graph |
| `hash_profile` | Canonicalization and hash profile; fixed to `rfc8785_sha256` |

### Graph hashing

The application process:

1. Parses the target graph as JSON.
2. Serializes it using RFC 8785 JSON Canonicalization Scheme.
3. Computes SHA-256 over the canonical UTF-8 bytes.
4. Prefixes the lowercase hexadecimal digest with `sha256:`.
5. Compares the result with `target_graph.graph_hash`.

Any graph-content difference causes overlay application to fail. Formatting
differences do not affect the canonical hash.

The overlay must be reviewed and rebound when graph content changes. The
application system must not update the graph hash automatically.

## `owner`

The owner object contains:

| Key | Meaning and use |
| --- | --- |
| `type` | Fixed to `human`; confirms that the overlay is not generator-owned |
| `owner_id` | Stable identity of the accountable policy owner |
| `display_name` | Optional reader-facing owner name |

Ownership information is governance metadata. It is not injected into node
prompts.

## `graph_guidance`

`graph_guidance` is an optional non-empty string applied to every node.

It is appropriate for cross-cutting human instructions such as:

- preserve uncertainty when required evidence is absent;
- apply a common documentation standard;
- prohibit a favorable conclusion when a specified prerequisite is missing.

The effective node prompt is constructed in this order:

```text
graph node.prompt

[Human graph guidance]
overlay.graph_guidance

[Human node guidance]
overlay.nodes[node_id].guidance
```

The labels and separators are deterministic executor-owned text. Human content
is never concatenated without a visible ownership boundary.

## `nodes`

`nodes` is keyed by graph node ID. Each key must already exist in the bound
graph. An overlay entry augments that node; it does not create a new node.

One overlay may touch several nodes. Nodes absent from the overlay execute using
the base graph plus optional graph-wide guidance.

Every node overlay must contain at least one supported field.

## Node overlay fields

| Key | Type | Design role |
| --- | --- | --- |
| `guidance` | string | Appends human-owned instructions to the node prompt |
| `result_guidance` | string | Appends human-owned expectations to the node’s `result_requirement` |
| `policy_refs` | array | Adds exact policy locations supporting the human instruction |
| `knowledge_refs` | array | Adds pinned immutable reference material |
| `skills` | array | Adds pinned skills available or required inside the node |
| `annotations` | string map | Stores human governance notes that are not sent to the agent |

### `guidance`

`guidance` constrains or completes the node operation.

It is appended to the prompt rather than replacing it. The source graph prompt
therefore remains visible and auditable alongside the human instruction.

Guidance must remain compatible with:

- the node category;
- declared reads and writes;
- the result behavior;
- policy grounding; and
- existing routes.

For example, guidance may define how missing evidence maps to an already
declared Decide outcome. It may not introduce an outcome absent from `next`.

### `result_guidance`

`result_guidance` is appended to the node’s `result_requirement`.

It may require the result summary to mention specific evidence, calculations,
dates, assumptions, or exception rules. It cannot change the category-defined
result shape.

For a Decide node, result guidance may describe the explanation expected for a
decision, but the returned outcome must still equal a declared route key.

### `policy_refs`

Each policy reference contains:

| Key | Meaning and use |
| --- | --- |
| `source_id` | Must resolve to a source in the bound graph’s `policy_sources` |
| `locator` | Exact policy section supporting the human addition |
| `content_hash` | Must match the bound policy-source version |

Overlay policy references are merged with the node’s graph policy references.
Duplicate references collapse by `(source_id, locator)` when their hashes
match. Conflicting hashes cause application failure.

### `knowledge_refs`

Each knowledge reference contains:

| Key | Meaning and use |
| --- | --- |
| `ref` | Stable reference to approved knowledge |
| `digest` | Digest of the exact content |
| `locator` | Optional subsection or record exposed to the node |

Overlay knowledge is merged with graph knowledge by reference and locator. A
matching reference with a different digest is a conflict and must be rejected.

### `skills`

Each skill binding contains:

| Key | Meaning and use |
| --- | --- |
| `ref` | Versioned skill reference |
| `digest` | Digest of the exact skill content |
| `use` | `required` or `available` |

Overlay skills are merged with graph skills by `ref`:

- a new reference is added;
- the same reference and digest is deduplicated;
- `required` dominates `available`;
- the same reference with a different digest is rejected.

Several nodes may bind the same skill. The skill remains a capability used
inside each node, not an independent graph node.

The overlay does not declare external effects. Actual skill and tool operations
are recorded in runtime node history.

### `annotations`

`annotations` is a map of human-owned governance metadata, such as:

- review tickets;
- policy-owner notes;
- change-request references; or
- maintenance reminders.

Annotations are retained with the overlay and application record. They are not
inserted into the agent prompt and are not copied into the graph’s closed node
schema.

## Permitted composition

The overlay may add:

```text
graph-wide guidance
node guidance
result guidance
policy references
knowledge references
skill bindings
human annotations
```

The overlay may not change:

```text
graph metadata
policy-source definitions
scope definitions
disposition vocabulary
state-key definitions
entry nodes
node IDs
node categories
reads
writes
control
next routes
```

Changes to these structural contracts require a graph artifact that passes the
complete graph-generation and review process.

## Deterministic application algorithm

An overlay application performs the following steps:

1. Validate the overlay against `overlay.schema.json`.
2. Require `overlay_metadata.lifecycle_status` to be `approved`.
3. Canonicalize and hash the target graph.
4. Match graph ID, graph version, and graph hash.
5. Confirm every overlay node ID exists in the graph.
6. Resolve and validate all added policy, knowledge, and skill references.
7. Copy the bound graph into an effective execution view.
8. Append graph-wide and node-specific guidance using fixed ownership labels.
9. Append result guidance to the node result requirement.
10. Merge policy, knowledge, and skill arrays using the declared conflict
    rules.
11. Validate the complete effective graph structurally and semantically.
12. Compute hashes for the overlay and effective execution view.
13. Persist an overlay-application record with the execution audit.

The source graph and overlay files are never modified during application.

## Application input and output

### Inputs

```json
{
  "graph": "<approved graph JSON>",
  "overlay": "<approved overlay JSON>"
}
```

### Effective node

For a touched node, the application output is conceptually:

```json
{
  "prompt": "<graph prompt>\\n\\n[Human graph guidance]\\n...\\n\\n[Human node guidance]\\n...",
  "result_requirement": "<graph requirement>\\n\\n[Human result guidance]\\n...",
  "policy_refs": [
    "<merged references>"
  ],
  "knowledge_refs": [
    "<merged references>"
  ],
  "skills": [
    "<merged bindings>"
  ]
}
```

All other node fields remain exactly as declared by the graph.

### Application record

The executor or graph compiler should retain:

```json
{
  "overlay_id": "paystub_policy_owner_overlay",
  "overlay_version": "1.0.0",
  "owner_id": "paystub_policy_owner",
  "target_graph_hash": "sha256:...",
  "overlay_hash": "sha256:...",
  "effective_graph_hash": "sha256:...",
  "applied_at": "2026-07-27T22:45:00Z"
}
```

This record makes the exact human contribution recoverable without placing
ownership or governance fields inside every node-history entry.

## Validation responsibilities

The standalone JSON Schema validates:

- required and closed fields;
- metadata and ownership shape;
- identifier and digest formats;
- lifecycle vocabulary;
- supported node additions; and
- non-empty overlay entries.

A graph-aware validator must also check:

1. The target graph ID and version match.
2. The canonical graph hash matches.
3. Every overlay node ID exists in the graph.
4. Every added policy reference resolves and matches the pinned policy hash.
5. Every knowledge reference resolves to its digest.
6. Every skill reference resolves to its digest.
7. Guidance does not introduce undeclared reads, writes, or routes.
8. Result guidance remains compatible with category result behavior.
9. Skill conflicts follow the merge rules.
10. The effective graph remains structurally valid.
11. The effective control graph remains acyclic and reachable.
12. Required state and node-history inputs remain available on every path.
13. Every Decide outcome remains one of the node’s declared routes.
14. An application record is stored for execution audit.
