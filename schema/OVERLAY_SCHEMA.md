# Policy Workflow Graph Overlay Schema v2.2

## Purpose

An overlay is a human-authored additive layer applied to one exact approved policy graph. It allows reviewed guidance, knowledge, and skills to be supplied without modifying the source graph.

An overlay may provide:

- graph-wide guidance;
- pre-run and post-run lifecycle hooks;
- node-specific guidance;
- node-specific pre-node and post-node hooks;
- additional immutable knowledge references; and
- additional node-specific skills.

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
    "pre_run": {
      "hook_class": "hooks/runtime_hooks.py:PreRunHook",
      "max_attempts": 3,
      "model_config": {"model": "global.anthropic.claude-sonnet-5", "alias": "high_thinking"}
    },
    "post_run": {"hook_class": "hooks/runtime_hooks.py:PostRunHook", "max_attempts": 3}
  }
}
```

Both fields are optional. Each value is an object with a required `hook_class` (`<relative-python-path>:<class-name>`, naming a concrete `GraphHook` subclass), a required `max_attempts` (integer, at least 1) and an optional `model_config` (see `model_config` below), which selects the model for that hook's agent. The executor validates that the path stays inside the policy package, snapshots the source file into the execution workspace, and loads the class at runtime. Hooks add execution behavior without changing graph topology or routing.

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
| `model_config` | Which configured model this node uses, and optionally its alias, from `config/agents.toml` |
| `local_tools` | Additional Python tools (config objects) made available to this node's agent |
| `mcp_tools` | Additional MCP tools (config objects) made available to this node's agent |

An individual node overlay may be empty. An empty node entry makes no change to that node.

## Node hooks

The closed `hooks` object inside a node overlay permits at most one class reference for each node-level position:

```json
{
  "nodes": {
    "check_ei_cap": {
      "hooks": {
        "pre_node": {"hook_class": "hooks/ei.py:PrepareEiInputs", "max_attempts": 3},
        "post_node": {
          "hook_class": "hooks/ei.py:VerifyEiResult",
          "max_attempts": 3,
          "model_config": {"model": "global.anthropic.claude-sonnet-5"}
        }
      }
    }
  }
}
```

Both fields are optional. Each value has the same object shape as a graph-level hook (`hook_class`, `max_attempts`, optional `model_config`) and must name a concrete `NodeHook` subclass. `pre_node` runs once before the node's first attempt; `post_node` runs once after the node records a completed attempt and before routing advances. Neither may change routing, attempt counters, or execution status.

## Node local tools

`local_tools` is an optional list of Python tool config objects made available to a node's agent:

```json
{
  "nodes": {
    "current_gross_pay_check": {
      "local_tools": [
        {"tool_reference": "tools/paystub_tools.py:sum_line_items", "max_call_cnt": 3}
      ]
    }
  }
}
```

Each object has a required `tool_reference` and an optional `max_call_cnt`: a positive integer, where an omitted or `null` limit means unlimited. A tool may be listed at most once per node. `max_call_cnt` caps how many times the agent may call the tool in one node attempt; a call past the cap is not run and the model receives an `ERROR: ...` tool result.

`tool_reference` uses `<relative-python-path>:<tool-name>` and must name a `BaseTool` instance created with LangChain's `@tool` decorator. The executor validates that the path stays inside the policy package, snapshots the source file into the execution workspace audit directory, and loads the tool object at runtime — once per node attempt, alongside that node's other agent tools. A node with no `local_tools` entry gets no additional local tools.

## Node MCP tools

`mcp_tools` is an optional list of MCP tool config objects (same shape and limits as `local_tools`) made available to a node's agent:

```json
{
  "nodes": {
    "current_net_pay_check": {
      "mcp_tools": [{"tool_reference": "paystub:compute_net_pay"}]
    }
  }
}
```

Each `tool_reference` uses `<server-name>:<tool-name>`. `<server-name>` is an entry under `[servers.<name>]` in `config/mcp.toml`, which may list any number of servers, each with a streamable-HTTP `url`; `<tool-name>` is a tool that server advertises. The servers are separate, already-running processes, so nothing is copied into the execution workspace and schema validation checks only the reference's shape. At load time, once per node attempt, the executor connects to the server, checks that it lists the tool, and converts it to a LangChain tool whose arguments and structured result are validated against the server's JSON Schemas. An unknown server name or an unreachable server fails the node attempt with a configuration error. Each call opens a fresh session.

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

`output_schema` is an optional JSON Schema object describing the structured result the node must produce. When present, the executor builds a per-node structured-output model from it and requires the node agent to return a matching object in the result's `structured_result` field. For a `no_llm` node, the node's `pre_node` hook returns that object instead, as its `structured_result`. It does not replace the graph `result_requirement` or the `decision` used for Decide routing; it only constrains the additional structured payload.

An empty or absent `output_schema` leaves the node result unconstrained beyond the standard result envelope.

## `agent_type`

`agent_type` is an optional switch selecting which agent runtime executes this node: `no_llm` (no LLM invocation), `deepagent` (the Deep Agents runtime), or `reactagent` (a LangChain ReAct agent). An absent `agent_type` uses the executor's default (`deepagent`). It does not change the node's category, prompt, or routing; it only selects which agent implementation runs the node's instructions. A `no_llm` decide node has no agent to choose its outcome, so its `pre_node` hook must return the branch key as `decision`.

## `model_config`

`model_config` is an optional object `{"model": "<id>", "alias": "<alias>"}`
selecting a model from `config/agents.toml`: `model` is a `[models."<id>"]` key and
`alias` is optional, naming a `[models."<id>".aliases.<alias>]` variant of that model.
Without `alias` the node uses the alias of the `agent` default in `[role_defaults]`, so the model must define an alias of that name; the base config is never used directly. With a live `ProviderSession`, the
executor resolves the selection in the node attempt's scope, including its provider
(`bedrock`, `sagemaker`) and inference parameters. An absent `model_config` uses the
`agent` default from `[role_defaults]`. An unknown model or alias is a configuration error;
a raw injected model does not resolve selections. The selected model's identifier and alias
are recorded per node in `agent_record.model_id` and `agent_record.alias`.

A hook slot (`hooks.pre_run`, `hooks.post_run`, `pre_node`, `post_node`) accepts the same `model_config`. It selects the model of that hook's agent: an omitted `alias` is the alias of the `hook` default, and an absent `model_config` uses the `hook` default. A model the hook author passes to `invoke_deep_agent()` or `invoke_base_model()` takes precedence.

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
  "agent_type": "<overlay agent_type, or the agent default>",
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
