# Policy Workflow Graph Overlay Schema v2.5.0

## Purpose

An overlay is a human-authored additive layer applied to one exact approved policy graph. It allows reviewed guidance, knowledge, and skills to be supplied without modifying the source graph.

An overlay may provide:

- graph-wide guidance;
- pre-run and post-run lifecycle hooks;
- node-specific guidance;
- node-specific pre-node and post-node hooks;
- additional immutable knowledge references;
- additional node-specific skills; and
- additional node-specific Python tools.

An overlay does not replace graph fields or modify routing. Guidance and node additions do not modify memory. A configured hook may request a runtime memory replacement through its validated `HookResult`; it does not alter the source memory template.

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

The closed `hooks` object permits at most one class reference for each graph-level position:

```json
{
  "hooks": {
    "pre_run": "hooks/runtime_hooks.py:PreRunHook",
    "post_run": "hooks/runtime_hooks.py:PostRunHook"
  }
}
```

Both fields are optional. Each value uses `<relative-python-path>:<class-name>` and must name a concrete `GraphHook` subclass. The executor validates that the path stays inside the policy package, snapshots the source file into the execution workspace, and loads the class at runtime. Hooks add execution behavior without changing graph topology or routing.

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
      "hooks": {},
      "knowledge_refs": [],
      "skills": [],
      "agent_type": "deepagent"
    }
  }
}
```

An overlay node may contain:

| Key | Meaning |
| --- | --- |
| `guidance` | Human instruction appended to this node's prompt |
| `hooks` | Human-authored `pre_node` and `post_node` hook class references for this node |
| `knowledge_refs` | Additional knowledge exposed to this node |
| `skills` | Additional skills made available to this node |
| `output_schema` | JSON Schema describing the structured result this node must return |
| `agent_type` | Which agent runtime executes this node: `no_llm`, `deepagent`, or `reactagent` |
| `model_profile` | Which configured model this node uses: an `[agents.<name>]` key from `config/agents.toml` |
| `tools` | Additional Python tool references made available to this node's agent |

An individual node overlay may be empty. An empty node entry makes no change to that node.

## Node hooks

The closed `hooks` object inside a node overlay permits at most one class reference for each node-level position:

```json
{
  "nodes": {
    "check_ei_cap": {
      "hooks": {
        "pre_node": "hooks/ei.py:PrepareEiInputs",
        "post_node": "hooks/ei.py:VerifyEiResult"
      }
    }
  }
}
```

Both fields are optional. Each value uses `<relative-python-path>:<class-name>` and must name a concrete `NodeHook` subclass. `pre_node` runs once before the node's first attempt; `post_node` runs once after the node records a completed attempt and before routing advances. Neither may change routing, attempt counters, or execution status.

## Node tools

`tools` is an optional list of Python tool references made available to a node's agent:

```json
{
  "nodes": {
    "current_gross_pay_check": {
      "tools": ["tools/paystub_tools.py:sum_line_items"]
    }
  }
}
```

Each value uses `<relative-python-path>:<tool-name>` and must name a `BaseTool` instance created with LangChain's `@tool` decorator. The executor validates that the path stays inside the policy package, snapshots the source file into the execution workspace audit directory, and loads the tool object at runtime — once per node attempt, alongside that node's other agent tools. A node with no `tools` entry gets no additional tools.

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

## `output_schema`

`output_schema` is an optional JSON Schema object describing the structured result the node must produce. When present, the executor builds a per-node structured-output model from it and requires the node agent to return a matching object in the result's `structured_result` field. It does not replace the graph `result_requirement` or the `outcome` used for Decide routing; it only constrains the additional structured payload.

An empty or absent `output_schema` leaves the node result unconstrained beyond the standard result envelope.

## `agent_type`

`agent_type` is an optional switch selecting which agent runtime executes this node: `no_llm` (no LLM invocation), `deepagent` (the Deep Agents runtime), or `reactagent` (a LangChain ReAct agent). An absent `agent_type` uses the executor's default (`deepagent`). It does not change the node's category, prompt, or routing; it only selects which agent implementation runs the node's instructions.

## `model_profile`

`model_profile` is an optional string naming an `[agents.<name>]` entry in `config/agents.toml` (for example `pii`). The executor resolves that entry to a concrete model through `ModelResolver`, so the node runs on the profile's provider (`bedrock` or `sagemaker`), model, and inference parameters. An absent `model_profile` uses the default `executor` profile. The selected model's identifier is recorded per node in `agent_record.model`.

## Permitted changes

An overlay may add:

```text
graph guidance
graph hooks
node guidance
node hooks
knowledge references
skill names
output schema
agent type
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
memory metadata
predefined memory variables
```

Structural graph changes require a new graph artifact. Memory-template changes require a newly generated and reviewed template.

## Deterministic application

The overlay application process:

1. Validates the overlay against `overlay.schema.json`.
2. Canonicalizes and hashes the target graph.
3. Matches the graph ID and graph hash.
4. Confirms every overlay node ID exists in the graph.
5. Resolves each knowledge and skill reference.
6. Resolves the graph and overlay content needed for each node input without changing either source artifact.
7. Appends graph-wide and node guidance with fixed labels.
8. Merges knowledge and skill arrays by `ref`.
9. Validates the resolved node input.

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
  "output_schema": "<overlay JSON Schema or absent>",
  "agent_type": "<overlay agent_type, or the executor default>",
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
