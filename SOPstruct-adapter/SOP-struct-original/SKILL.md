---
name: sop-struct
description: >
  Convert Standard Operating Procedures (SOPs) and policy documents into structured Directed Acyclic Graph (DAG) representations using the SOPStruct methodology. Use this skill whenever the user asks to "convert SOP", "structure SOP", "create DAG from procedure", "SOPStruct", "parse policy document", "structure a workflow", "generate workflow graph", or provides a policy/procedure document and asks for a structured, graph-based, or decision-tree representation. Tailored for BMO banking SOPs but works on any procedural document. Also trigger when the user mentions "SOP to JSON", "procedure to flowchart", "decision tree from SOP", or wants to visualize procedure dependencies.
---

# SOPStruct — SOP-to-DAG Structuring Skill

Transform unstructured Standard Operating Procedures into structured Directed Acyclic Graph (DAG) representations that capture logical and temporal dependencies between procedure steps.

Based on the SOPStruct methodology (Garg et al., 2025): Segment → Structure → Aggregate → Validate.

## Output

Two files saved alongside the source document:

- `<source_name>_sopstruct.json` — The full structured DAG with metadata, subtasks, edges, and validation scores
- `<source_name>_sopstruct_diagram.md` — A Mermaid flowchart rendering of the DAG

Read `References/schema.md` for the exact JSON schema before generating output.

---

## Pipeline Overview

```
┌──────────────┐   ┌──────────────┐   ┌──────────────┐   ┌──────────────┐   ┌──────────────┐
│ 1. Segment   │ → │ 2. Structure │ → │ 3. Aggregate │ → │ 4. Validate  │ → │ 5. Render    │
│    the SOP   │   │ each segment │   │  sub-graphs  │   │    the DAG   │   │   outputs    │
└──────────────┘   └──────────────┘   └──────────────┘   └──────────────┘   └──────────────┘
```

---

## Step 1 — Segmentation

Read the full SOP document and partition it into coherent segments. Each segment is a self-contained sub-workflow that can be independently structured.

### How to identify segment boundaries

For BMO banking SOPs, use these signals (in priority order):

1. **`## Section` headings** — Major workflow phases (e.g., "Procedure Steps", "Raise Dispute", "Create Claim", "Email Dispute Resolution Form", "Mandatory Disclosures", "Memo Account")
2. **`### Step N` headings** — Individual procedure steps. Group consecutive steps that belong to the same logical phase into one segment.
3. **Thematic shifts** — Changes in actor, system, or purpose (e.g., switching from customer interaction to system data entry)
4. **Pre-procedural sections** — "Important Notes", "Write-off Guidelines", "Important Reminders" are each their own segment (category: Knowledge), separate from the main procedure flow.

For non-BMO SOPs, look for:
- Numbered sections or phases
- Changes in responsible party or system
- Natural breakpoints where one process completes before another begins

### Segmentation output

Produce a segments array:

```json
{
  "segments": [
    {
      "segment_id": 1,
      "title": "Pre-Procedure: Important Notes & Write-off Guidelines",
      "boundary_start": "## Important Notes",
      "boundary_end": "## Important Reminders",
      "step_range": null
    },
    {
      "segment_id": 2,
      "title": "Authentication & Account Review",
      "boundary_start": "### Step 1",
      "boundary_end": "### Step 2 (end)",
      "step_range": "Steps 1–2"
    }
  ]
}
```

Target 3–8 segments. If a segment has more than ~10 subtasks after structuring, consider splitting it. If the SOP is short (<500 words), a single segment is acceptable.

---

## Step 2 — Structure Generation

For each segment, decompose it into subtasks (DAG nodes) and identify dependencies (DAG edges).

Read `References/categories.md` for the five category definitions and BMO-specific examples.

### Decomposition rules

1. **One subtask per distinct action, decision, or information unit.** Don't merge unrelated actions into a single subtask, and don't split a single atomic action into multiple subtasks.

2. **If/Then tables → Decision node + conditional child nodes.** The decision node's category is `"Decision"`. Each row in the If/Then table that leads to a different outcome becomes a separate child subtask (or an edge to an existing subtask). Preserve the condition text in the child's `description`.

3. **`END` markers → Terminal nodes.** Any path that ends with `END` produces a leaf node with no children. Set `outputs` to describe the terminal state (e.g., `["call_closed"]`, `["customer_redirected"]`).

4. **"Go to Step N" → Cross-segment edge.** Create an edge from the current subtask to the subtask representing Step N. If Step N is in a different segment, note it — these will be connected during aggregation.

5. **"Refer to [Procedure XYZ]" → External reference node.** Create a subtask with category `"Knowledge"` or `"Information Extraction"` whose description captures the external procedure name and link. This node is a leaf unless the SOP says to return and continue after the external procedure.

**Inline document citation rule:** Whenever the SOP says "refer to" or "per" a named document, the subtask must include the reference in both places:

The description field should include at least the policy/job-aid number (e.g., "per MLB008"), and it may include the full document name. The `external_references` field must always include the full document name together with the policy/job-aid number.

Both of the following formats are acceptable:

`"description": "...delete the token per MLB008,"` + `"external_references": ["MLB008 - Digital Wallet Managing Token Access"]` `"description": "...delete the token per MLB008 - Digital Wallet Managing Token Access."` + `"external_references": ["MLB008 - Digital Wallet Managing Token Access"]`
6. **System-specific branches (TS2 vs NCCS)** — When the SOP provides parallel instructions for different systems, create a Decision node for system selection, then separate child subtasks for each system path. Both paths rejoin at the next common step.

7. **Conditional branch blockquotes** — These appear as `> **Conditional branch:**` in BMO SOPs. Treat them exactly like If/Then table rows: create edges to the specified targets.

### Per-subtask specification

For each subtask, specify all fields from the schema:

```json
{
  "name": "authenticate_caller",
  "description": "Authenticate the caller using JA0628 - Authentication Process Matrix.",
  "dependencies": [],
  "inputs": ["caller_identity", "account_number"],
  "inputs_from_dependencies": {},
  "outputs": ["authenticated_caller_type"],
  "category": "Human Input"
}
```

Key guidance for each field:

- **name**: Use `snake_case`, descriptive, unique across the entire SOP. Include the step number if it maps to one (e.g., `step1_authenticate_caller`).
- **description**: Preserve the procedural detail from the SOP. Include specific system screens, codes, and scripts verbatim. Do not summarize away actionable details. **When the SOP says "refer to [document]" or "per [job aid]", include the full document name and policy/job-aid number inline in the description** (e.g., `"refer to JA0111 - Chargeback Reference Guide"`), not only in `external_references`. Users read the description to understand what to do; they should not need to cross-reference the `external_references` array just to know which document to open.
- **dependencies**: List the `name` values of all subtasks that must complete before this one can begin. This includes both data dependencies and temporal ordering.
- **inputs**: Only list inputs that come from the initial state (provided at the start of the procedure), NOT from other subtasks. Common initial-state inputs: `customer_call`, `account_number`, `card_number`, `transaction_details`.
- **inputs_from_dependencies**: Map `{ "dependency_subtask_name": ["output_it_provides"] }`. Every item here must reference a subtask listed in `dependencies`, and the referenced output must exist in that subtask's `outputs`.
- **outputs**: What this subtask produces or makes available for downstream subtasks. Be specific: `"caller_type"` not `"result"`.
- **category**: One of the five categories. Read `References/categories.md` if unsure.

### Runtime-optimization fields (reduce LLM calls & prompts)

After assigning the core fields, add these optional fields so the execution engine can run common paths deterministically instead of calling the LLM or prompting the operator. See `References/schema.md` for exact definitions and `References/categories.md` for per-category authoring guidance.

- **static_prompt**: Pre-authored exact wording for the node (the question to ask, the action to perform, or the terminal closing script). Add it whenever the wording is known up front — the engine emits it verbatim and skips LLM generation.
- **match** (on conditional edges out of a Decision): a deterministic routing rule `{ "field", "op", "value" }`. Set the Decision's **decision_field** and add a `match` to each branch so the engine routes with no LLM call when the value is already known.
- **query** + **reference_documents** (Information Extraction only): when the node looks a fact up in a referenced document, the engine loads the document and extracts the answer with one focused LLM call instead of prompting the operator.
- **skippable_if_known**: lets the engine skip a node whose outputs are already in collected data. Defaults: `true` for Human Input / Information Extraction, `false` for Information Processing.
- **output_requirements**: per-output gating level — `{ "<output>": "required" | "confirm" | "optional" }` — that tells the deterministic engine when it may advance. `required` blocks until the value exists (decision fields and consumed outputs), `confirm` needs a human acknowledgement (Information Processing actions), `optional` never blocks. Omit to let the engine derive the level automatically; set it only to override a derived default.
- **optional**: marks a data-gathering node whose outputs are **not used anywhere** in the graph (see Step 3.8). The engine prompts each field with a "provide value or reply 's' to skip" affordance and continues even if the operator skips. Always pair with `skippable_if_known: true`.

### Handling multi-column decision tables

BMO SOPs frequently use tables with 2–3 columns representing different conditions:

```
| Condition A | Condition B | Condition C |
|-------------|-------------|-------------|
| Action A    | Action B    | Action C    |
```

Model this as:
1. A parent Decision node that evaluates the condition
2. One child node per column, with the condition stored in the child's `description`
3. Edges from the Decision node to each child

---

## Step 3 — Aggregation

Merge all segment sub-graphs into a single DAG.

1. **Connect cross-segment edges:** Resolve all "Go to Step N" references by connecting the source subtask to the target subtask across segments.

2. **Identify the global start node:** The first subtask of the first procedural segment (usually Step 1). Pre-procedural Knowledge segments (Important Notes, Write-off Guidelines) are connected as dependencies of the start node or as standalone reference nodes that the start node can access.

3. **Identify terminal nodes:** All subtasks with `END` markers and no outgoing edges.

4. **Compute `initial_state`:** The union of all `inputs` fields from subtasks that have no dependencies (root nodes). These represent what must be known/available when the procedure begins.

5. **Compute `goal_state`:** All `outputs` from terminal nodes that are not consumed as `inputs_from_dependencies` by any other subtask. These represent the final outcomes of the procedure.

6. **Build the edges array:** Flatten all parent→child relationships into an explicit edge list:
   ```json
   { "from": "subtask_name_a", "to": "subtask_name_b", "condition": "optional condition label" }
   ```
   Include the `condition` field when the edge is conditional (from a Decision node). Leave it `null` for unconditional sequential edges.

7. **Cycle check:** Verify the graph is acyclic. If a cycle is detected, it indicates a modeling error — review the dependencies and fix. SOPs are inherently acyclic (procedures end, they don't loop back). If the SOP has retry/loop semantics (e.g., "if rejected, go back to Step 3"), model this as a separate re-entry node rather than creating a cycle.

### Step 3a. — Unused-Output Detection (mark optional/skippable nodes)

After the full edge list, `initial_state`, and `goal_state` are built, audit every node's `outputs` to find data that is gathered but never used. This prevents the engine from forcing the operator to supply values that do not affect the procedure.

**Procedure:**

1. Compute the set of **consumed outputs** — an output name is "consumed" if it is: - listed in a **non-Decision** node's `inputs_from_dependencies` (a downstream step actually reads the value), **or** - referenced by the `field` of any edge `match` rule (drives routing), **or** - part of `goal_state` (a final outcome).

> A `Decision` node that only *lists* an output in its `inputs_from_dependencies` does **not** consume it — a Decision mechanically uses an input only through a `match` rule. So an output that feeds an unstructured Decision (no `match` on that field) counts as unused informational context.

2. For each **non-terminal** node in a data-gathering category (`Human Input` or `Information Extraction`) that declares at least one output: if **none** of its outputs are in the consumed set, the node is a **candidate** — its data is not mechanically used anywhere.

3. Triage each candidate (do not blindly mark them all): - **Truly informational** (the SOP gathers it for context/record but it never changes the outcome, e.g. `step3_check_cof_and_cash_advances`) → mark it: - `"optional": true` - `"skippable_if_known": true` - Add (or extend) `static_prompt` to state the data is optional and may be skipped. - **Should drive routing but feeds an unstructured Decision** (the downstream Decision logically branches on this value but has no `match` rule yet) → the better fix is to add a `decision_field` + `match` rules to that Decision. Once the `match` references the field, it becomes "consumed" and drops off the candidate list. Do **not** mark it optional.

4. Record each candidate and the action you took in the `validation.issues` list, e.g. `"Optional: step3_check_cof_and_cash_advances outputs are not consumed downstream — marked optional/skippable."` or `"Routing gap: step7_lookup_chargeback_code feeds step7_decide_code_exists with no match rule — added match on chargeback_reason_code."`

> **Do not** mark a node optional if any of its outputs are consumed, if it is a `Decision` / `Information Processing` / terminal node, or if the SOP explicitly requires the data to be captured for the record (even if unused for routing). In the latter case, leave it required and note the rationale in `validation.issues`.

The engine ships a helper that performs exactly this analysis: `sop_graph_engine.loader.find_unused_output_nodes(dag)` returns the candidate node ids. An output counts as *consumed* when read by a non-Decision node, by a **structured Decision** (one with a `match` rule), or by an edge `match.field`; it is *unused* when it only feeds an unstructured Decision. Use the helper to verify your triage is complete.

---

## Step 4 — Validation

Run three deterministic checks and one LLM-based completeness check.

### 4a. Deterministic Checks

**Connectivity Check (Structured Plan Score)**
- Starting from the global start node, perform a breadth-first traversal using the edges array.
- Every subtask in `structured_sop` must be reachable from the start node.
- Score: `(reachable_nodes / total_nodes) * 100`
- If score < 100%, list the unreachable nodes — they likely have missing dependency edges.

**Dependency Score**
- For each subtask, check that every key in `inputs_from_dependencies` appears in the subtask's `dependencies` array.
- Score: `(subtasks_passing / total_subtasks) * 100`
- List any violations: "Subtask X references input from Y, but Y is not in its dependencies."

**Input-from-Dependency Score**
- For each subtask, check that every input listed in `inputs_from_dependencies` for a given dependency actually appears in that dependency's `outputs` array.
- Score: `(subtasks_passing / total_subtasks) * 100`
- List any violations: "Subtask X expects 'foo' from Y, but Y's outputs are ['bar', 'baz']."

### 4b. LLM Completeness Check

Re-read the original SOP document and perform three comparisons:

**Plan Initial State Validation**
- Compare `initial_state` from the DAG against the preconditions/inputs stated or implied in the SOP's opening sections.
- Flag any inputs present in the SOP but missing from `initial_state`, or vice versa.
- Score: percentage of SOP initial inputs correctly captured.

**Plan Goal State Validation**
- Compare `goal_state` from the DAG against the outcomes/endpoints stated in the SOP.
- Every `END` path in the SOP should have a corresponding terminal node in the DAG.
- Score: percentage of SOP endpoints correctly captured.

**Plan Completeness Score**
- Walk through the original SOP section by section.
- For each substantive instruction, condition, action, or piece of information, verify that a corresponding subtask exists in the DAG.
- Flag: (a) **Omissions** — SOP content with no corresponding subtask. (b) **Hallucinations** — subtasks in the DAG that have no basis in the SOP.
- Score: `(matched_items / total_SOP_items) * 100`

### Validation output

Store all scores and issues in the `validation` block of the JSON output:

```json
"validation": {
  "structured_plan_score": 100,
  "dependency_score": 100,
  "input_from_dependency_score": 100,
  "plan_initial_state_validation": 95,
  "plan_goal_state_validation": 97,
  "plan_completeness_score": 94,
  "issues": [
    "Omission: Write-off guideline for NCCS <$50 not captured as a separate subtask",
    "Minor: Knowledge node for provincial legislation could be more detailed"
  ]
}
```

If any deterministic score is below 100%, fix the DAG before finalizing. Iterate: adjust dependencies, add missing edges, correct input/output mappings, then re-run the checks. The deterministic scores should always reach 100% in the final output.

---

## Step 5 — Render Outputs

### 5a. JSON Output

Save the complete DAG as `<source_name>_sopstruct.json`.

Read `References/schema.md` for the full schema specification. Validate the JSON structure before writing the file.

### 5b. Hybrid Diagram (Mermaid + Node Catalog + Edge Table)

Generate a **hybrid validation document** and save it as `<source_name>_sopstruct_diagram.md`.

The hybrid format has three complementary sections:
1. **Mermaid flow diagram** — validates structure, routing, and branching visually
2. **Node Specification Catalog** — validates every node's full content (description, I/O, refs)
3. **Edge Specification Table** — validates every edge's condition text and type

This design enables systematic human validation: the diagram verifies flow/ordering, the tables verify content accuracy field-by-field. All three sections use **Diagram IDs** (short labels like `S1`, `S4D`, `K2`) as cross-references.

#### Node shapes by category

| Category | Mermaid Shape | Style |
|----------|---------------|-------|
| Human Input | `([rounded])` stadium | `fill:#E8F5E9,color:#000` |
| Information Processing | `[rectangle]` | `fill:#E3F2FD,color:#000` |
| Information Extraction | `[(cylinder)]` | `fill:#FFF3E0,color:#000` |
| Knowledge | `{{hexagon}}` | `fill:#F3E5F5,color:#000` |
| Decision | `{diamond}` | `fill:#FFF9C4,color:#000` |
| Terminal (END) | `((circle))` | `fill:#FFCDD2,color:#000` |

#### Section 1: Mermaid Flow Diagram

The output `.md` file should begin with a fenced mermaid block showing the full workflow. Use **abbreviated labels** in nodes — the full descriptions live in the Node Catalog below.

    # SOPStruct Diagram: <SOP Title>

    ## Overview
    - **N subtasks** | **M edges** | **T terminal (END) nodes** | **S segments** - **Global start:** `<start_node_name>` - **Primary success path:** Step 1 → 2 → ... → N

    ## Full Workflow

    ```mermaid
    graph TD
        classDef humanInput fill:#E8F5E9,color:#000,stroke:#4CAF50
        classDef infoProc fill:#E3F2FD,color:#000,stroke:#2196F3
        classDef infoExtract fill:#FFF3E0,color:#000,stroke:#FF9800
        classDef knowledge fill:#F3E5F5,color:#000,stroke:#9C27B0
        classDef decision fill:#FFF9C4,color:#000,stroke:#FFC107
        classDef terminal fill:#FFCDD2,color:#000,stroke:#F44336

        S1([Step 1: Authenticate Caller]):::humanInput
        S2[Step 2: Review Account]:::infoProc
        S1 --> S2
        ...
        S18((Step 18: Memo Account — END)):::terminal
    ```

**Diagram ID conventions:**
- `S<N>` for main step nodes (e.g., `S1`, `S2`, `S3`)
- `S<N>D` for decision nodes at step N (e.g., `S1D`, `S2D`)
- `S<N>_END<K>` for terminal nodes from step N (e.g., `S1_END1`, `S4_END3`)
- `S<N><suffix>` for sub-actions within step N (e.g., `S3NCC`, `S3COF`, `S4MC`)
- `K<N>` for knowledge nodes (e.g., `K1`, `K2`, `K3`)
- `REF` for reference/lookup nodes

#### Section 2: Node Specification Catalog

After the diagram and legend, generate a **Node Specification Catalog** organized by segment. Each segment gets its own table. Every node from the JSON's `structured_sop` must appear exactly once in these tables.

Table columns:

| Column | Content |
|--------|---------|
| `#` | Sequential row number across all segments (1, 2, 3, ...) |
| `Diagram ID` | The short ID used in the Mermaid diagram (e.g., `S1`, `S4D`, `K2`) |
| `Node ID` | The `name` field from the JSON (e.g., `step1_authenticate_caller`) |
| `Category` | The node category (abbreviated: Human Input, Info Processing, Info Extraction, Knowledge, Decision) |
| `END?` | Yes/No — whether this is a terminal node |
| `Description` | The **full** `description` field from the JSON, preserving all operational detail, system screens, codes, phone numbers, and scripts |
| `Inputs` | Initial-state inputs (from `inputs` field). Use `—` if empty |
| `Dependencies → Inherited Outputs` | Map from `dependencies` and `inputs_from_dependencies`: format as `dep_name → output1, output2`. Use **(root node)** for nodes with no dependencies. For reference edges, append `(ref)` |
| `Outputs` | All items from the `outputs` field |
| `External References` | All items from `external_references`. Use `—` if empty |

Example row:

```
| 4 | S1 | `step1_authenticate_caller` | Human Input | No | Authenticate the caller using JA0628 — Authentication Process Matrix. Verify the caller's identity before proceeding with any dispute-related actions. | customer_call, account_number | *(root node — no dependencies)* | caller_identity_verified | JA0628 |
```

Prefix each segment table with a heading:

```markdown
### Segment N — <Segment Title> (Steps X–Y)
```

Add a validation guide blockquote before the first table:

```markdown
> **Validation guide:** Cross-reference each row's `Diagram ID` against the diagram above.
> Verify (1) description matches the SOP, (2) inputs/outputs are correctly mapped,
> (3) dependencies are accurate, (4) external references are complete.
```

#### Section 3: Edge Specification Table

After the Node Catalog, generate an **Edge Specification Table** listing every edge from the JSON's `edges` array. This enables validation of branching logic and conditions.

Table columns:

| Column | Content |
|--------|---------|
| `#` | Sequential edge number (1, 2, 3, ...) |
| `From (Diagram ID)` | The short Mermaid ID of the source node |
| `From Node ID` | The `from` field from the JSON edge |
| `To (Diagram ID)` | The short Mermaid ID of the target node |
| `To Node ID` | The `to` field from the JSON edge |
| `Edge Type` | One of: sequential, conditional, reference |
| `Condition` | The `condition` field from the JSON edge. Use `—` if null |

Add a validation guide blockquote:

```markdown
> **Validation guide:** Verify each edge matches the branching logic in the SOP.
> Each row maps to an arrow in the diagram. Sequential = unconditional flow.
> Conditional = decision branch. Reference = contextual link (dashed arrow).
```

#### Guidelines for readable diagrams

- Use abbreviated but recognizable labels in the Mermaid diagram (full descriptions live in the Node Catalog).
- For Decision nodes with many branches (>4), use a subgraph to keep it readable.
- Add edge labels for conditional branches: `-->|"condition"| target`.
- If the diagram exceeds ~60 nodes, split into sub-diagrams per segment and add a top-level overview diagram showing segment relationships.
- Ensure every Diagram ID in the Mermaid block has a corresponding row in the Node Catalog.
- Ensure every edge arrow in the Mermaid block has a corresponding row in the Edge Table.

---

## Execution Checklist

When invoked, follow this sequence:

- [ ] Read the source SOP document fully
- [ ] Read `References/schema.md` for the output JSON schema
- [ ] Read `References/categories.md` for category definitions
- [ ] Optionally read `References/example.md` for a worked example
- [ ] **Segment** the SOP into 3–8 coherent segments
- [ ] **Structure** each segment into subtasks with full node specifications
- [ ] **Aggregate** segments into a unified DAG
- [ ] **Validate** — run all 3 deterministic checks; fix until all are 100%
- [ ] **Validate** — run LLM completeness check; note scores and issues
- [ ] **Render** — write the JSON file
- [ ] **Render** — write the Mermaid diagram file
- [ ] Report the validation scores and any issues to the user

---

## Edge Cases

- **Very long SOPs (>5000 words):** Process one segment at a time. Structure each segment independently, then aggregate. This prevents context overload.
- **SOPs with loops ("go back to Step 3 if rejected"):** Model as a re-entry edge but add a `"loop_note"` field to the edge. The DAG remains acyclic by treating re-entry as a new path fork, not a back-edge.
- **SOPs referencing external procedures:** Create a Knowledge/Information Extraction node with the external procedure name and link. Do not expand the external procedure's internal steps — that requires a separate invocation on that procedure.
- **SOPs with no clear step numbering:** Use thematic analysis to identify natural subtask boundaries. Each distinct action, decision, or information lookup is a subtask.
- **Multiple parallel paths (e.g., TSYS vs NCCS):** Use a Decision node to fork, separate subtask chains for each path, and a merge point where the paths rejoin.
