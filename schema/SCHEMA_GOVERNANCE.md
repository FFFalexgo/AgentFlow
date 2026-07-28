# Policy Workflow Schema Governance

## Purpose

This document governs how the graph, overlay, and runtime-state schemas work
together.

The three artifacts deliberately separate:

- the approved execution design;
- human-owned additions to that design; and
- the mutable record of what happened during execution.

This separation keeps policy interpretation, human intervention, and runtime
evidence independently reviewable.

## Schema package

| Machine schema | Example | Human reference | Responsibility |
| --- | --- | --- | --- |
| [`graph.schema.json`](graph.schema.json) | [`graph.example.json`](graph.example.json) | [`GRAPH_SCHEMA.md`](GRAPH_SCHEMA.md) | Approved policy graph: nodes, state contracts, control flow, policy grounding, and skill bindings |
| [`overlay.schema.json`](overlay.schema.json) | [`overlay.example.json`](overlay.example.json) | [`OVERLAY_SCHEMA.md`](OVERLAY_SCHEMA.md) | Human-owned additions applied to one exact graph |
| [`runtime-state.schema.json`](runtime-state.schema.json) | [`runtime-state.example.json`](runtime-state.example.json) | [`RUNTIME_STATE_SCHEMA.md`](RUNTIME_STATE_SCHEMA.md) | Mutable working state and append-only node execution history |

The `*.schema.json` files are machine contracts. The `*.example.json` files are
illustrative instances, not additional schemas. The Markdown references explain
semantics and graph-aware rules that standalone JSON Schema cannot express.
The runtime-state example depicts execution without an overlay, so its
effective graph hash is the approved base graph hash.

A deployed policy normally uses instance names such as:

```text
policy.md
graph.json
overlay.json          # optional
runtime-state.json
```

Those instances are validated against the package schemas above.

## Artifact ownership

| Artifact | Primary owner | Mutability | Main question answered |
| --- | --- | --- | --- |
| Policy source and reference data | Policy owner | Immutable per approved version | What does the policy say? |
| Graph | Graph-generation and approval process | Immutable after approval | What operations, data, and routes constitute the policy workflow? |
| Overlay | Named human policy owner | Edited through a separately versioned approval process | What approved human guidance, references, or skills must be added? |
| Effective graph | Overlay compiler | Derived and immutable | What exact execution contract results from the approved graph and overlay? |
| Runtime state | Executor | Mutable through validated atomic commits | What values exist, what did each node produce, and where is execution now? |
| Skills and knowledge artifacts | Capability or knowledge registry owner | Immutable per digest | What approved capability or reference content can a node use? |

No artifact silently assumes ownership of another artifact’s data:

- an overlay does not rewrite the graph;
- runtime state does not redefine a state key or route;
- a skill does not become a graph node;
- node history does not become a state key; and
- the agent does not directly mutate canonical runtime state.

## End-to-end lifecycle

```mermaid
flowchart LR
    P[Policy source<br/>policy.md] --> I[Ingest and segment]
    R[Reference data] --> I
    I --> G[Policy-to-graph generator]
    G --> GD[Graph candidate]
    GD --> GV[Structural, graph, data-flow,<br/>and semantic validation]
    GV --> HR{Human approval}
    HR -->|revise| G
    HR -->|approve| AG[Approved graph]

    HO[Human policy owner] --> OD[Overlay authoring]
    AG -->|overlay present| OV[Overlay validation]
    OD --> OV
    OV --> OC[Deterministic overlay compiler]
    AG --> OC
    OC --> EG[Effective graph]
    AG -->|no overlay| EG

    S[Approved skills and tools] --> EX[Executor]
    K[Immutable knowledge] --> EX
    EG --> EX
    SI[Initial state values] --> EX
    EX --> RS[Runtime state]

    RS --> AUD[Audit and review]
    AG --> AUD
    OD --> AUD
    EG --> AUD
```

The policy-to-graph generator may be agentic. Approval, schema validation,
hashing, overlay application, runtime state commits, and route enforcement are
deterministic application responsibilities.

## The three execution layers

### 1. Graph: approved execution design

The graph contains the contracts needed before execution begins:

- provenance and version metadata;
- immutable policy sources;
- allowed scope names;
- policy-specific disposition vocabulary;
- typed state-key definitions;
- entry nodes;
- node prompts and result requirements;
- policy and knowledge references;
- node-specific skills;
- declared state and node-history reads;
- declared state writes;
- failure and retry controls; and
- node-local next routes.

The graph is declarative. It says what an executor is allowed and required to
do, but it does not claim that those actions have occurred.

### 2. Overlay: human-owned additive instruction

An overlay is optional. It is bound to one exact approved graph by:

- graph ID;
- graph version; and
- canonical graph content hash.

It may add:

- graph-wide guidance;
- node guidance;
- result guidance;
- policy references;
- immutable knowledge references;
- skill bindings; and
- governance annotations.

It may not change:

- graph topology;
- node IDs or categories;
- state keys;
- reads or writes;
- control behavior;
- routes; or
- policy-source definitions.

The overlay compiler produces an effective execution view without changing
either source artifact.

### 3. Runtime state: working values and execution history

Runtime state has three root components:

```json
{
  "runtime_metadata": {},
  "state_values": {},
  "node_history": {}
}
```

`state_values` contains typed data reusable across nodes. `node_history`
contains each node’s semantic result and execution audit. They are sibling
namespaces because they serve different purposes.

## Artifact and hash relationships

```mermaid
flowchart TD
    PS[Policy source bytes] -->|content_hash| G[Approved graph]
    KR[Knowledge or skill bytes] -->|digest| G
    G -->|canonical base_graph_hash| O[Approved overlay]
    O -->|canonical overlay_hash| C[Overlay compiler]
    G --> C
    C -->|canonical effective_graph_hash| E[Effective graph]
    E -->|runtime_metadata.graph_hash| RT[Runtime state]
    C --> AR[Overlay application record]
    AR -->|base hash + overlay hash + effective hash| AUD[Audit lookup]
```

### Hash rules

1. Policy, knowledge, and skill references use content digests to pin exact
   immutable content.
2. The overlay’s `target_graph.graph_hash` always identifies the approved base
   graph before overlay application.
3. The compiler computes an overlay hash and effective-graph hash.
4. `runtime_metadata.graph_hash` identifies the effective graph actually given
   to the executor.
5. When no overlay is used, the effective graph is the approved base graph and
   the two graph hashes are equal.
6. The overlay application record maps:

   ```text
   base_graph_hash + overlay_hash -> effective_graph_hash
   ```

7. The application record belongs to the compilation/deployment audit store.
   It is not inserted into `state_values` or `node_history`.

JSON content hashing must use the canonicalization profile declared by the
schema documentation. Formatting-only differences must not change an artifact
hash.

## Effective-graph construction

Overlay application is a deterministic compilation step:

1. Validate the base graph against `graph.schema.json`.
2. Validate the overlay against `overlay.schema.json`.
3. Require approved lifecycle states.
4. Verify the overlay’s graph ID, graph version, and base graph hash.
5. Verify every overlaid node exists.
6. Resolve every added policy, knowledge, and skill reference.
7. Copy the base graph into a derived working object.
8. Append guidance using fixed ownership labels.
9. Merge references and skills using the overlay conflict rules.
10. Validate the complete effective graph.
11. Compute base, overlay, and effective hashes.
12. Retain the application record.

The compiler must reject:

- the same reference with a conflicting digest;
- guidance requiring undeclared inputs, outputs, or routes;
- a Decide result outside the base node’s declared outcomes; or
- any effective graph that fails graph validation.

## Graph control flow

Control flow is stored in each node’s `next` object. There is no separate edge
artifact.

For Observe and Process nodes:

```json
{
  "next": {
    "on_complete": {
      "to": [
        "next_node"
      ]
    }
  }
}
```

For Decide nodes:

```json
{
  "next": {
    "within_cap": {
      "to": [],
      "disposition": "clear"
    },
    "over_cap": {
      "to": [
        "prepare_review_note"
      ],
      "disposition": "suspicious"
    }
  }
}
```

The directed edge set is derived as:

```text
for every node N:
    for every route in N.next:
        for every target T in route.to:
            add directed edge N -> T
```

Graph validation uses this derived edge set for:

- endpoint validation;
- entry-node reachability;
- cycle detection;
- terminal-node detection; and
- fan-out and fan-in topology analysis.

`to: []` ends that route. Multiple targets express fan-out. A node becomes
eligible only when its route has been activated and all required reads can be
resolved.

The schemas identify fan-in without adding an edge or join object. Before
concurrent fan-out is enabled, a deployment must adopt one deterministic
fan-in scheduling rule and validate graphs against it. Until that rule is
implemented, the executor must reject graphs with ambiguous fan-in rather than
guess whether one or every incoming branch is required.

## Node execution contract

Each node combines four contracts:

| Contract | Graph fields | Purpose |
| --- | --- | --- |
| Semantic | `category`, `prompt`, `result_requirement`, `policy_refs`, `knowledge_refs`, `skills` | Defines what the node means and what the agent must produce |
| Data | `reads`, `writes`, referenced `state_keys` | Defines permitted input and typed shared output |
| Control | `control` | Defines retry, missing-input, invalid-output, and execution-error behavior |
| Routing | `next` | Defines allowed downstream routes and disposition contributions |

The identity of the model or agent implementation is not part of the graph
contract. The executor may choose an implementation, but the same data,
semantic, control, and route validations still apply.

## Node categories and results

The graph uses three categories:

| Category | Purpose | Result behavior |
| --- | --- | --- |
| Observe | Acquire or interpret information from a document, person, system, or approved knowledge | Summary with supporting evidence |
| Process | Calculate, transform, compose, or carry out an information-processing operation | Summary; evidence may be included |
| Decide | Select exactly one declared policy outcome | Outcome, summary, and supporting evidence |

Observe includes document and predefined-rule retrieval. Process intentionally
covers inseparable calculation-and-fill operations; the schema does not force a
fragile distinction between “derive” and “act.”

A node result is not automatically a state value:

```text
node result -> node_history[node_id][attempt].result
typed reusable output -> state_values[state_key]
```

This distinction prevents every explanation from becoming shared state while
still allowing downstream nodes to read prior results.

## Node input and output flow

```mermaid
sequenceDiagram
    participant X as Executor
    participant G as Effective graph
    participant R as Runtime state
    participant C as Capability registry
    participant A as Node agent
    participant V as Validator

    X->>G: Load node contract
    X->>R: Resolve reads.state_values
    X->>R: Resolve reads.node_history
    R-->>X: Frozen input snapshots
    X->>C: Resolve and verify skill/reference digests
    C-->>X: Approved node capabilities
    X->>A: Prompt + result requirement + references + skills + inputs
    A-->>X: Semantic result + proposed state outputs
    X->>X: Attach captured skill, tool, error, and approval events
    X->>V: Validate result, writes, route, and controls

    alt valid
        V-->>X: Accept
        X->>R: Atomically commit state writes and node history
        X->>G: Select declared route
        X->>R: Update status and disposition
    else invalid and retry allowed
        V-->>X: Reject with validation issues
        X->>A: Retry under control.max_attempts
    else invalid and no retry
        V-->>X: Block, fail, or request review
        X->>R: Append non-completed node-history attempt
    end
```

### Inputs supplied to the node

The executor supplies:

- resolved state snapshots under graph read aliases;
- selected prior node-result snapshots under history read aliases;
- the effective prompt and result requirement;
- policy and knowledge references;
- resolved node-specific skills; and
- the node’s execution limits.

### Output returned by the node

The node returns:

- one category-compatible semantic result;
- proposed state outputs keyed by write alias.

The agent’s response is a proposal. Trusted executor middleware records actual
skill, tool, and error events, while the approval subsystem records approval
events. Only the executor can validate and commit canonical runtime state.

## State values and node history

```mermaid
flowchart LR
    SV[state_values<br/>typed reusable facts] -->|reads.state_values| N[Current node]
    NH[node_history<br/>prior semantic results] -->|reads.node_history| N
    N --> RES[Semantic result]
    N --> OUT[Typed state outputs]
    RES -->|append| NH2[node_history current node]
    OUT -->|validate and commit| SV2[state_values]
    CALLS[Actual model, skill, tool,<br/>error, and approval events] --> NH2
```

### State values

`state_values` is keyed by graph state key. Each state key:

- repeats its declared scope;
- stores separate cells under `by_scope`;
- exposes a current value; and
- retains accepted write history.

The graph state-key contract remains authoritative for value type, storage
mode, whether initial input is allowed, and repeated-write behavior.

### Node history

`node_history` is keyed by node ID and contains an ordered array of attempts.
Each attempt records:

- scope context and retry number;
- frozen inputs;
- semantic result;
- committed state outputs;
- agent record;
- actual skill and tool calls;
- errors; and
- approvals.

Downstream history reads copy selected result snapshots into the receiving
node’s own input record. They do not rely on an internal history-entry ID.

## Skill and tool governance

The graph and runtime record different facts:

| Graph or overlay | Runtime history |
| --- | --- |
| Skill is available or required | Skill was actually used |
| Skill reference and digest | Exact applied reference and digest |
| Node may use a capability | Actual tool operation and outcome |

A skill:

- is a reusable capability invoked inside a node;
- does not own state-key reads or writes;
- cannot bypass the node’s declared data contract;
- must resolve to the pinned digest; and
- may expose tools only through the executor’s allowlist.

The executor records actual tool behavior. The graph does not attempt to
predict whether the agent will choose a tool or whether that tool has an
external effect.

## Memory boundaries

| Memory class | Location | Runtime prompt behavior |
| --- | --- | --- |
| Immutable policy, graph, overlay, skills, and reference data | Approved artifact stores | Loaded only as required by the current node |
| Case working state | `runtime-state.state_values` | Selected through declared state reads |
| Prior node outcomes | `runtime-state.node_history` | Selected through declared history reads |
| Node scratch context | Executor or agent-local temporary storage | Discarded after the attempt unless promoted through a declared result or write |
| Execution audit | `runtime-state.node_history` plus artifact/application logs | Read for audit; exposed to nodes only through declared history reads |
| Cross-run learned memory | Outside this schema package | Disabled unless separately designed and approved |

Agent-framework memory or checkpoint state must not silently become canonical
policy-workflow memory. Canonical reusable data and audit history must pass
through the runtime-state contracts.

## Disposition governance

Execution `status` and policy `disposition` are independent:

- `status` answers whether the workflow is initialized, running, completed,
  blocked, awaiting review, or failed;
- `disposition` answers the current policy classification.

The graph defines:

- allowed disposition levels;
- the default value; and
- the aggregation rule.

A completed Decide result selects a route. That route may contribute a
disposition. The executor aggregates all contributions according to the graph
policy and stores the current result in runtime metadata.

An agent cannot invent a disposition. It selects a declared Decide outcome;
the route contract determines the contribution.

## Validation layers

| Layer | Artifact | Representative checks |
| --- | --- | --- |
| JSON structure | Graph, overlay, runtime | Required keys, types, enums, closed objects, digest formats |
| Graph integrity | Graph/effective graph | Node IDs, route targets, entry nodes, reachability, acyclicity |
| Data flow | Graph/effective graph | Read/write keys, producers, availability before read, write-policy consistency |
| Policy grounding | Graph/effective graph | Source IDs, locators, content hashes, node coverage |
| Capability binding | Graph/effective graph | Skill resolution, digest match, node binding, availability/required semantics |
| Overlay compatibility | Graph + overlay | Exact target hash, node existence, additive-only merge, conflict detection |
| Runtime conformance | Effective graph + runtime | Graph pin, state types, attempts, inputs, outputs, results, routes, disposition |
| Semantic evaluation | Policy + graph | Omission, hallucination, ambiguous routing, unsupported interpretation |

Standalone JSON Schema implements only the first layer. Cross-artifact and
semantic validators are required before approval or execution.

## Failure boundaries

### Graph-generation failure

The candidate graph remains unapproved. No runtime execution is allowed.

### Overlay-compilation failure

The base graph remains valid and unchanged. The overlay is rejected until
corrected or rebound.

### Node-execution failure

No proposed state output commits. The executor records a failed, blocked,
skipped, or review-required attempt according to the node control contract.

### Runtime persistence failure

State writes and the corresponding completed node-history entry must be one
transaction. The executor must not expose a partially committed node.

## Non-negotiable invariants

1. Every runtime document resolves to one exact effective graph hash.
2. Every overlay resolves to one exact approved base graph hash.
3. Neither overlay application nor execution mutates the approved graph.
4. Every node result obeys its category and declared routes.
5. Every shared state write is declared, typed, and committed atomically.
6. Every downstream input is declared in the receiving node’s reads.
7. Every actual skill or tool call is recorded in node history.
8. Scratch reasoning is not durable state unless promoted through a declared
   result or state write.
9. Graph, overlay, runtime, skills, and reference artifacts retain immutable
   version or digest identities.
10. Agent-framework persistence is operational infrastructure, not a
    replacement for the governed runtime-state record.
