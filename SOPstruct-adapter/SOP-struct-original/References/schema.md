# SOPStruct JSON Output Schema

This document defines the exact JSON structure that the SOPStruct skill must produce.

---

## Top-Level Structure

```json
{
  "sop_metadata": { ... },
  "segments": [ ... ],
  "structured_sop": { ... },
  "edges": [ ... ],
  "initial_state": [ ... ],
  "goal_state": [ ... ],
  "validation": { ... }
}
```

---

## Field Definitions

### `sop_metadata`

Descriptive information about the source SOP.

```json
{
  "sop_metadata": {
    "title": "Dispute Notification (CCE0001) / Fraud & Non-Fraud",
    "version": "V58.0",
    "source_file": "CCE0001.md",
    "domain": "Banking — Credit Card Disputes",
    "generated_at": "2026-05-28T14:30:00Z",
    "total_subtasks": 42,
    "total_edges": 55,
    "total_segments": 6,
    "total_terminal_nodes": 12
  }
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `title` | string | yes | The SOP's title, taken from the document header |
| `version` | string | no | Version identifier if present in the SOP |
| `source_file` | string | yes | Filename of the source SOP document |
| `domain` | string | no | Domain classification (e.g., "Banking", "Healthcare", "IT Operations") |
| `generated_at` | string | yes | ISO 8601 timestamp of when the DAG was generated |
| `total_subtasks` | int | yes | Count of nodes in `structured_sop` |
| `total_edges` | int | yes | Count of items in `edges` |
| `total_segments` | int | yes | Count of items in `segments` |
| `total_terminal_nodes` | int | yes | Count of subtasks with no outgoing edges |

---

### `segments`

The segmentation result from Step 1.

```json
{
  "segments": [
    {
      "segment_id": 1,
      "title": "Pre-Procedure: Important Notes & Guidelines",
      "boundary_start": "## Important Notes",
      "boundary_end": "## Procedure Steps",
      "step_range": null,
      "subtask_names": [
        "knowledge_provincial_legislation",
        "knowledge_writeoff_guidelines",
        "knowledge_important_reminders"
      ]
    },
    {
      "segment_id": 2,
      "title": "Authentication & Account Review",
      "boundary_start": "### Step 1",
      "boundary_end": "### Step 2 (end)",
      "step_range": "Steps 1–2",
      "subtask_names": [
        "step1_authenticate_caller",
        "step1_end_us_authorized_user",
        "step1_end_can_man_customer",
        "step2_review_account",
        "step2_end_resolved"
      ]
    }
  ]
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `segment_id` | int | yes | Sequential ID starting from 1 |
| `title` | string | yes | Descriptive title for the segment |
| `boundary_start` | string | yes | The heading or marker where this segment begins in the source |
| `boundary_end` | string | yes | The heading or marker where this segment ends |
| `step_range` | string | no | Human-readable step range (e.g., "Steps 1–2"), null for non-step segments |
| `subtask_names` | string[] | yes | List of subtask `name` values belonging to this segment |

---

### `structured_sop`

The core DAG: a dictionary of subtask nodes keyed by subtask name.

```json
{
  "structured_sop": {
    "step1_authenticate_caller": {
      "name": "step1_authenticate_caller",
      "description": "Authenticate the caller using JA0628 - Authentication Process Matrix. Determine caller type: Primary, Co-borrower, POA, Authorized User, or CAN/MAN customer.",
      "dependencies": [],
      "inputs": ["customer_call", "account_number"],
      "inputs_from_dependencies": {},
      "outputs": ["authenticated_caller_type"],
      "category": "Human Input",
      "step_number": 1,
      "segment_id": 2,
      "is_terminal": false,
      "external_references": ["JA0628 - Authentication Process Matrix"],
      "static_prompt": "Authenticate the caller using JA0628 - Authentication Process Matrix. Confirm the caller's identity, then record the verification result and account number.",
      "skippable_if_known": true,
      "interaction": "collect"
    }
  }
}
```

#### Subtask Node Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `name` | string | yes | Unique identifier in `snake_case`. Include step number if applicable (e.g., `step4_determine_disputability`). |
| `description` | string | yes | Detailed process description. Preserve system screen names, codes, scripts, and exact phrasing from the SOP. Do not summarize away actionable details. |
| `dependencies` | string[] | yes | List of subtask `name` values that must complete before this subtask. Empty array `[]` for root nodes. |
| `inputs` | string[] | yes | Inputs from the initial state (not from dependencies). These are things available at the start of the procedure. Empty array `[]` if all inputs come from dependencies. |
| `inputs_from_dependencies` | object | yes | Map of `{ "dependency_name": ["output_name_1", "output_name_2"] }`. Every key must appear in `dependencies`. Every value must appear in that dependency's `outputs`. Empty object `{}` for root nodes. |
| `outputs` | string[] | yes | What this subtask produces. Must be non-empty. Terminal nodes output things like `["call_closed"]`, `["customer_redirected_to_merchant"]`. |
| `category` | string | yes | One of: `"Human Input"`, `"Information Processing"`, `"Information Extraction"`, `"Knowledge"`, `"Decision"`. See `categories.md`. |
| `step_number` | int | no | The SOP step number this subtask corresponds to, if applicable. `null` for non-step subtasks. |
| `segment_id` | int | yes | Which segment this subtask belongs to. |
| `is_terminal` | bool | yes | `true` if this subtask has no outgoing edges (an END node). |
| `external_references` | string[] | no | List of external procedures, job aids, or documents referenced by this subtask. Preserve exact names and codes. |
| `static_prompt` | string | no | Pre-authored, exact text the engine should show the operator for this node (the question to ask, the instruction to perform, or the terminal closing script). When present, the engine emits it verbatim and **does not call the LLM** to generate wording. Omit only when the wording genuinely must be generated dynamically from collected data. Applies to `Human Input`, `Information Extraction`, `Information Processing`, and terminal nodes. |
| `skippable_if_known` | bool | no | Whether the engine may skip this node (no prompt, no LLM) when **all** its `outputs` are already present in collected data (prefilled or streamed in). Defaults: `true` for `Human Input` and `Information Extraction`; `false` for `Information Processing` (actions still require a done-confirmation). Set explicitly to override. |
| `output_requirements` | object | no | Per-output requirement level: `{ "<output_name>": "required" \| "confirm" \| "optional" }`. Controls when the deterministic engine may advance past this node. **`required`** — the engine blocks until the output has a value (used for decision fields and outputs consumed downstream). **`confirm`** — the value may be present but a human must explicitly acknowledge before advancing (used for `Information Processing` actions). **`optional`** — never blocks traversal. When omitted, the engine derives a level automatically: `confirm` for `Information Processing` / `interaction: "confirm"` nodes, `required` for decision fields and consumed outputs, `optional` otherwise. Provide this only to override the derived default. |
| `optional` | bool | no | Marks a data-gathering node whose outputs are **not consumed** anywhere in the graph (not read by any `inputs_from_dependencies`, not referenced by any edge `match` rule, and not part of `goal_state`). When `true`, the engine renders each field prompt with a "provide value or reply 's' to skip" affordance and proceeds even if every field is skipped (skipped fields are stored as `"skipped"`). Optional nodes are always treated as skippable. Pair with `skippable_if_known: true`. Only valid on non-terminal `Human Input` / `Information Extraction` nodes. See Step 3.8 of the skill. |
| `interaction` | string | no | Hint for how the engine should treat the node: `"collect"` (gather a value), `"confirm"` (acknowledge an action is done), or `"auto"` (no human turn expected). Advisory only. |
| `query` | string | no | **Information Extraction only.** A precise description of the single fact to retrieve from the referenced document(s) (e.g., "the chargeback reason code that applies to a 'goods not received' dispute"). When set together with `reference_documents` and a document loader is configured, the engine fetches the document and extracts the answer with one focused LLM call instead of asking the operator. |
| `reference_documents` | string[] | no | **Information Extraction only.** Document ids/titles the engine should load and search to satisfy `query` (e.g., `["JA0111 - Chargeback Reference Guide"]`). May reuse values from `external_references`. |
| `decision_field` | string \| string[] | no | **Decision only.** The collected-data key(s) that drive this decision. Documents which prior output determines the branch; helps authors place correct `match` rules on the outgoing edges. |

---

### `edges`

Explicit edge list representing all dependencies and conditional branches.

```json
{
  "edges": [
    {
      "from": "step1_authenticate_caller",
      "to": "step2_review_account",
      "condition": "Caller is Primary, Co-borrower, or POA",
      "edge_type": "conditional"
    },
    {
      "from": "step1_authenticate_caller",
      "to": "step1_end_us_authorized_user",
      "condition": "US Consumer account - Authorized User",
      "edge_type": "conditional"
    },
    {
      "from": "step2_review_account",
      "to": "step3_review_transaction",
      "condition": null,
      "edge_type": "sequential"
    }
  ]
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `from` | string | yes | Source subtask `name` |
| `to` | string | yes | Target subtask `name` |
| `condition` | string | no | The condition under which this edge is taken. `null` for unconditional/sequential edges. |
| `edge_type` | string | yes | One of: `"sequential"` (unconditional, proceed to next), `"conditional"` (taken only when condition is met), `"reference"` (edge to a Knowledge/external reference node) |
| `match` | object | no | **Conditional edges only.** A machine-evaluable rule that lets the engine pick this branch **without an LLM call**. Shape: `{ "field": <collected-data key>, "op": <operator>, "value": <expected> }`. See below. |

#### `match` rules (deterministic Decision routing)

Add a `match` object to each conditional edge out of a `Decision` node so the engine can route deterministically whenever the driving data is already known. If exactly one edge matches, the engine takes it silently (no LLM, no confirmation prompt). If none match, several match, or the driving field is missing, the engine falls back to the LLM evaluation + operator confirmation.

```json
{
  "from": "step1_decide_caller_type",
  "to": "step1_end_us_auth_user",
  "condition": "US Consumer Authorized User",
  "edge_type": "conditional",
  "match": { "field": "caller_type_classification", "op": "equals", "value": "us_auth_user" }
}
```

Supported `op` values:

| `op` | Meaning | `value` type |
|------|---------|--------------|
| `equals` | Case-insensitive string equality | scalar |
| `in` | Field value is one of the listed options | array |
| `contains` | Field value contains the substring | string |
| `gt` | Numeric field > value | number |
| `lt` | Numeric field < value | number |
| `exists` | Field is present and non-null (`value` ignored) | — |

Authoring guidance:
- The `field` should be one of the producing node's `outputs` (typically the `decision_field` of the Decision node) or an `initial_state` key.
- Prefer normalized enum-like values (`"us_auth_user"`, `"primary"`, `"can_man"`) in both the upstream node's expected outputs and the `match.value`.
- Cover every branch with a `match` rule where the routing is mechanical. Leave `match` off only for branches that genuinely require human/LLM judgment — those fall through to the LLM path automatically.

---

### `initial_state`

Union of all `inputs` fields from root nodes (subtasks with empty `dependencies`).

```json
{
  "initial_state": [
    "customer_call",
    "account_number",
    "card_number",
    "transaction_details",
    "sop_reference_documents"
  ]
}
```

---

### `goal_state`

Outputs from terminal nodes that are not consumed by any other subtask.

```json
{
  "goal_state": [
    "call_closed",
    "claim_created_and_memoed",
    "customer_redirected_to_merchant",
    "customer_redirected_to_external_procedure",
    "fraud_investigation_initiated"
  ]
}
```

---

### `validation`

Results from the validation step (Step 4).

```json
{
  "validation": {
    "structured_plan_score": 100,
    "dependency_score": 100,
    "input_from_dependency_score": 100,
    "plan_initial_state_validation": 96,
    "plan_goal_state_validation": 98,
    "plan_completeness_score": 94,
    "total_sop_items_checked": 85,
    "matched_items": 80,
    "omissions": [
      "Write-off guideline for NCCS <$50 not captured as separate subtask"
    ],
    "hallucinations": [],
    "issues": [
      "Minor: Knowledge node for provincial legislation could include keyword list"
    ]
  }
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `structured_plan_score` | number | yes | Connectivity: % of nodes reachable from start. Must be 100 in final output. |
| `dependency_score` | number | yes | % of subtasks where `inputs_from_dependencies` keys ⊆ `dependencies`. Must be 100. |
| `input_from_dependency_score` | number | yes | % of subtasks where dependency inputs match upstream outputs. Must be 100. |
| `plan_initial_state_validation` | number | yes | LLM assessment: % of SOP initial inputs captured. |
| `plan_goal_state_validation` | number | yes | LLM assessment: % of SOP endpoints captured. |
| `plan_completeness_score` | number | yes | LLM assessment: % of SOP content with corresponding subtasks. |
| `total_sop_items_checked` | int | no | How many substantive SOP items were checked for completeness. |
| `matched_items` | int | no | How many of those items had matching subtasks. |
| `omissions` | string[] | yes | SOP content not represented in the DAG. |
| `hallucinations` | string[] | yes | DAG content not grounded in the SOP. |
| `issues` | string[] | yes | Any other validation notes or warnings. |

---

## Validation Rules Summary

The following invariants must hold in the final output:

1. Every subtask `name` in `structured_sop` must appear in exactly one segment's `subtask_names`.
2. Every `from` and `to` in `edges` must be a valid key in `structured_sop`.
3. Every key in a subtask's `inputs_from_dependencies` must appear in that subtask's `dependencies`.
4. Every value in a subtask's `inputs_from_dependencies[dep_name]` must appear in `structured_sop[dep_name].outputs`.
5. Every subtask with `is_terminal: true` must have no outgoing edges.
6. Every subtask with `is_terminal: false` must have at least one outgoing edge.
7. The graph must be acyclic (no cycles in the edges).
8. `initial_state` = union of `inputs` from all subtasks where `dependencies == []`.
9. `goal_state` = outputs from terminal nodes not consumed by any other subtask's `inputs_from_dependencies`.
10. `sop_metadata.total_subtasks` must equal `len(structured_sop)`.
11. `sop_metadata.total_edges` must equal `len(edges)`.
12. `sop_metadata.total_segments` must equal `len(segments)`.
13. `sop_metadata.total_terminal_nodes` must equal the count of subtasks with `is_terminal: true`.

## Optimization Fields — Authoring Rules

These optional fields let the runtime engine avoid unnecessary LLM calls and human prompts. They are all backward-compatible (an older JSON without them still runs).

14. If an edge has a `match`, its `field` should be one of the upstream Decision node's `outputs` (ideally its `decision_field`) or an `initial_state` key.
15. `match.op` must be one of: `equals`, `in`, `contains`, `gt`, `lt`, `exists`.
16. For `op: "in"`, `match.value` must be an array. For `gt`/`lt`, it must be numeric.
17. A node's `static_prompt`, when present, must be self-contained text the operator can act on without further generation.
18. `query` and `reference_documents` may only appear on `Information Extraction` nodes, and `reference_documents` entries should also appear in `external_references`.
19. `skippable_if_known` defaults: `true` for `Human Input` and `Information Extraction`, `false` for `Information Processing`. Only set it to override these defaults.
20. `optional: true` may only appear on non-terminal `Human Input` / `Information Extraction` nodes whose outputs are **not** consumed by any `inputs_from_dependencies`, any edge `match.field`, or `goal_state`. Always pair it with `skippable_if_known: true`. Use `loader.find_unused_output_nodes(dag)` to verify candidates deterministically.
