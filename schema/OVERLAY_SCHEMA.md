# Policy Workflow Graph Overlay Schema v2.2

## Purpose

An overlay is a graph-bound layer applied to one exact policy graph. It carries generated per-node output contracts and allows reviewed human guidance, knowledge, and skills without modifying the source graph.

An overlay may provide:

- graph-wide guidance;
- pre-run and post-run lifecycle hooks;
- node-specific guidance;
- additional immutable knowledge references; and
- additional node-specific skills.
- a Draft 2020-12 output schema for a node's complete `NodeResult` object.

An overlay does not replace graph fields or modify routing. A configured lifecycle hook may return dynamic runtime-state updates through its validated `HookResult`; persistence remains executor-owned.

## Composition model

```text
approved graph ─────┐
                    ├── executor ──> resolved input for the current node agent
approved overlay ───┘
```

The resolved node input is the graph node’s prompt, knowledge, and skills plus any applicable overlay additions. It is assembled immediately before the node agent runs and is not a third stored schema artifact. The source graph and overlay remain unchanged.

## Root object

```json
{
  "overlay_metadata": {},
  "graph_guidance": "...",
  "hooks": {},
  "nodes": {}
}
```

| Key | Type | Required | Meaning |
| --- | --- | --- | --- |
| `overlay_metadata` | object | yes | Identifies the overlay and binds it to one exact graph |
| `graph_guidance` | string | no | Guidance applied to every graph node; may be empty |
| `hooks` | object | no | Optional human-authored pre-run and post-run hook class references |
| `nodes` | map | yes | Additions for specific existing graph nodes; may be empty |

## `hooks`

The closed `hooks` object permits at most one class reference for each lifecycle position:

```json
{
  "hooks": {
    "pre_run": "hooks/runtime_hooks.py:PreRunHook",
    "post_run": "hooks/runtime_hooks.py:PostRunHook"
  }
}
```

Both fields are optional. Each value uses `<relative-python-path>:<class-name>`. The executor validates that the path stays inside the policy package, snapshots the source file into the execution workspace, and loads a concrete `Hook` subclass at runtime. Hooks add execution behavior without changing graph topology or routing.

The root object is closed. Unsupported keys are rejected.

## `overlay_metadata`

```json
{
  "overlay_id": "paystub_policy_owner_overlay",
  "version": "1.0.0",
  "target_graph": {
    "graph_id": "paystub_ei_validation",
    "graph_hash": "sha256:..."
  }
}
```

| Key | Meaning |
| --- | --- |
| `overlay_id` | Stable identity shared by revisions of the same overlay |
| `version` | Version of the overlay content |
| `target_graph` | Exact graph identity and hash to which the overlay may be applied |

The overlay instance contains one `version`. The overlay schema version is identified by `overlay.schema.json` and its `$id`; it is not repeated in the instance.

## `target_graph`

| Key | Meaning |
| --- | --- |
| `graph_id` | Must equal `graph.graph_metadata.graph_id` |
| `graph_hash` | SHA-256 digest of the exact canonical target graph |

Both values must match before the overlay is applied. The graph hash prevents an overlay reviewed against one graph revision from being applied to different graph content.

## `graph_guidance`

`graph_guidance` is an optional human instruction applied to every node. An empty string means that the overlay supplies no graph-wide guidance.

Appropriate guidance is cross-cutting, such as:

- preserve material uncertainty;
- do not infer missing evidence;
- use a common documentation convention; or
- apply a shared constraint across all node operations.

The executor adds graph guidance to each node instruction using a visible ownership boundary:

```text
<graph node prompt>

[Human graph guidance]
<overlay graph guidance>
```

The overlay does not replace the graph prompt.

## `nodes`

`nodes` is keyed by graph node ID. Every key must already exist in the bound graph.

```json
{
  "nodes": {
    "check_ei_cap": {
      "guidance": "...",
      "knowledge_refs": [],
      "skills": [],
      "output_schema": {}
    }
  }
}
```

An overlay node may contain:

| Key | Meaning |
| --- | --- |
| `guidance` | Human instruction appended to this node’s prompt |
| `knowledge_refs` | Additional knowledge exposed to this node |
| `skills` | Additional skills made available to this node |
| `output_schema` | JSON Schema injected into the node prompt and enforced after structured parsing |

An individual node overlay may be empty. P2G-generated packages include one entry and output schema for every executable node.

## `output_schema`

`output_schema` is a valid Draft 2020-12 JSON Schema describing the complete fixed `NodeResult` envelope: `summary`, optional Decide-only `outcome`, `evidence_refs`, `reason_codes`, and `state_updates`. The executor includes the schema in the node system prompt as the required output format. After native structured parsing and category validation, the executor validates the same result against this schema. Failure is handled as `invalid_output`.

The graph compiler derives these contracts from the Policy-grounded node, result requirement, category, and Decide branch keys. Human edits require normal overlay review and a version change.

## Node guidance

Node `guidance` is an optional instruction appended after graph-wide guidance. An empty string is treated the same as no node guidance and is not added to the effective prompt.

```text
<graph node prompt>

[Human graph guidance]
<overlay graph guidance>

[Human node guidance]
<overlay node guidance>
```

The labels and ordering are deterministic executor-owned text.

Guidance may clarify how to perform the node or how existing policy conditions should be interpreted. For a Decide node, it may describe when an existing branch is appropriate.

Guidance may not:

- introduce a branch absent from the graph node;
- select or return a next-node ID;
- change the node category;
- replace the graph result requirement;
- change retry controls; or
- alter graph topology.

Any expectation about the semantic result belongs in `guidance`; there is no separate `result_guidance` field.

## `knowledge_refs`

Each knowledge reference contains:

| Key | Meaning |
| --- | --- |
| `ref` | Stable reference to approved knowledge |

Overlay knowledge is merged with graph knowledge by `ref`. A new reference is added and a duplicate reference is included only once.

Knowledge references provide immutable information. They do not modify the graph’s approved policy sources.

## `skills`

`skills` is an array of unique, safe directory names. Overlay skill names are appended to graph skill names in first-seen order, and duplicate names are included only once.

An overlay-added skill is available to the node agent, which decides whether to use it. Actual skill execution is recorded in node history.

## Permitted changes

An overlay may add:

```text
graph guidance
lifecycle hooks
node guidance
knowledge references
skill names
node output schemas
```

An overlay may not change:

```text
graph metadata
policy sources
entry nodes
node IDs
node categories
node prompts
result requirements
controls
next-node lists
branch names, descriptions, or next-node lists
```

Structural graph changes require a new graph artifact. Memory-template changes require a newly generated and reviewed template.

## Deterministic application

The overlay application process:

1. Validates the overlay against `overlay.schema.json`.
2. Canonicalizes and hashes the target graph.
3. Matches the graph ID and graph hash.
4. Confirms every overlay node ID exists in the graph.
5. Resolves each knowledge and skill reference.
6. Validates every node output schema as Draft 2020-12 JSON Schema.
7. Resolves the graph and overlay content needed for each node input without changing either source artifact.
8. Appends graph-wide and node guidance with fixed labels.
9. Includes the node output schema with a fixed output-contract label.
10. Merges knowledge and skill arrays by `ref`.
11. Validates the resolved node input.

## Resolved node input

For a touched node, the executor conceptually resolves:

```json
{
  "prompt": "<graph prompt>\\n\\n[Human graph guidance]\\n...\\n\\n[Human node guidance]\\n...",
  "result_requirement": "<unchanged graph result requirement>",
  "knowledge_refs": [
    "<merged references>"
  ],
  "skills": [
    "<merged skill names>"
  ],
  "control": "<unchanged graph control>",
  "routing": "<unchanged graph next or branches>"
}
```

Nodes absent from `overlay.nodes` still receive optional graph-wide guidance. All graph fields not explicitly augmented remain unchanged.

## Overlay provenance

The executor should retain:

```json
{
  "overlay_id": "paystub_policy_owner_overlay",
  "version": "1.0.0"
}
```

The overlay identity and version identify the human additions used for the execution. The exact history binding will be added after the overlay contract is approved.

## Validation responsibilities

The standalone JSON Schema validates:

- required and closed fields;
- the format of `overlay_id`, `graph_id`, and node IDs;
- graph-hash formatting within `overlay_metadata`;
- metadata and target-graph shape;
- supported node additions; and
- knowledge and skill reference shapes.

`overlay_id`, `graph_id`, and node IDs are identifiers: stable machine-readable names matching `^[a-z][a-z0-9_]*$`, such as `paystub_policy_owner_overlay` or `check_ei_cap`.

A deterministic graph-aware validator must also confirm:

1. The graph ID and canonical graph hash match.
2. Every overlay node ID exists in the graph.
3. Every knowledge reference can be resolved.
4. Every skill reference can be resolved.
5. Duplicate knowledge and skill references are collapsed by `ref`.
6. Overlay application leaves every structural graph field unchanged.
7. Overlay identity and version are retained with the execution.

Whether guidance is compatible with the node category, result requirement, branches, and policy meaning is a semantic review question. Generic JSON Schema and deterministic code cannot prove this. The deterministic executor only prevents the overlay structure itself from editing those graph fields.
