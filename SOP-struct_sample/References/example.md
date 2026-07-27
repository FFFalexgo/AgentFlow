# SOPStruct Worked Example — CCE0001 (Partial)

This is a partial worked example showing how the SOPStruct pipeline transforms the BMO Dispute Notification SOP (CCE0001) into a structured DAG. Only a subset of segments and subtasks are shown for illustration. The full output would contain all 18 steps plus pre-procedural knowledge nodes.

---

## Step 1 Result — Segmentation

```json
{
  "segments": [
    {
      "segment_id": 1,
      "title": "Pre-Procedure: Important Notes, Write-off Guidelines & Reminders",
      "boundary_start": "## Important Notes",
      "boundary_end": "## Procedure Steps",
      "step_range": null,
      "subtask_names": [
        "knowledge_provincial_legislation",
        "knowledge_written_dispute_requests",
        "knowledge_supporting_documentation_rules",
        "knowledge_stop_letter_triggers",
        "knowledge_writeoff_mc_visa",
        "knowledge_writeoff_nccs",
        "knowledge_writeoff_debit_mc",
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
        "step1_decide_caller_type",
        "step1_end_us_authorized_user",
        "step1_end_can_man_escalation",
        "step2_review_account",
        "step2_decide_credits_resolve",
        "step2_end_resolved"
      ]
    },
    {
      "segment_id": 3,
      "title": "Transaction Review & Dispute Eligibility",
      "boundary_start": "### Step 3",
      "boundary_end": "### Step 5 (end)",
      "step_range": "Steps 3–5",
      "subtask_names": ["..."]
    },
    {
      "segment_id": 4,
      "title": "Fraud Handling & Chargeback Initiation",
      "boundary_start": "### Step 6",
      "boundary_end": "### Step 9 (end)",
      "step_range": "Steps 6–9",
      "subtask_names": ["..."]
    },
    {
      "segment_id": 5,
      "title": "Claim Creation & Dispute Resolution Forms",
      "boundary_start": "### Step 10",
      "boundary_end": "### Step 16 (end)",
      "step_range": "Steps 10–16",
      "subtask_names": ["..."]
    },
    {
      "segment_id": 6,
      "title": "Mandatory Disclosures & Memo",
      "boundary_start": "### Step 17",
      "boundary_end": "### Step 18 (end)",
      "step_range": "Steps 17–18",
      "subtask_names": ["..."]
    }
  ]
}
```

---

## Step 2 Result — Structure Generation (Segment 2 only)

### Subtask: `step1_authenticate_caller`

```json
{
  "name": "step1_authenticate_caller",
  "description": "Authenticate the caller using JA0628 - Authentication Process Matrix. Verify the caller's identity before proceeding with any dispute-related actions.",
  "dependencies": [],
  "inputs": ["customer_call", "account_number"],
  "inputs_from_dependencies": {},
  "outputs": ["caller_identity_verified"],
  "category": "Human Input",
  "step_number": 1,
  "segment_id": 2,
  "is_terminal": false,
  "external_references": ["JA0628 - Authentication Process Matrix"]
}
```

### Subtask: `step1_decide_caller_type`

```json
{
  "name": "step1_decide_caller_type",
  "description": "Determine the caller type and route accordingly. Caller types: (1) Primary, Co-borrower, Power of Attorney (POA) - proceed to Step 2. (2) US Consumer account - Authorized User - tell customer we need Primary or Co-borrower, END. (3) Authorized User/Signer - can request chargeback on their own access only; if request is on another access, advise only Primary/Co-borrower can make that request. (4) CAN/MAN customer - send email to CCC.ChargebackEscalations@bmo.com with subject 'CAN/MAN Chargeback', include card number, name, preferred language, date/time, nature of call, preferred callback time; memo NAMD/AAME screen, END.",
  "dependencies": ["step1_authenticate_caller"],
  "inputs": [],
  "inputs_from_dependencies": {
    "step1_authenticate_caller": ["caller_identity_verified"]
  },
  "outputs": ["caller_type_classification", "caller_authorized_access_scope"],
  "category": "Decision",
  "step_number": 1,
  "segment_id": 2,
  "is_terminal": false,
  "external_references": []
}
```

### Subtask: `step1_end_us_authorized_user`

```json
{
  "name": "step1_end_us_authorized_user",
  "description": "US Consumer account Authorized User: Tell customer we need to speak with the Primary or Co-borrower. End the call.",
  "dependencies": ["step1_decide_caller_type"],
  "inputs": [],
  "inputs_from_dependencies": {
    "step1_decide_caller_type": ["caller_type_classification"]
  },
  "outputs": ["call_closed_need_primary"],
  "category": "Information Processing",
  "step_number": 1,
  "segment_id": 2,
  "is_terminal": true,
  "external_references": []
}
```

### Subtask: `step1_end_can_man_escalation`

```json
{
  "name": "step1_end_can_man_escalation",
  "description": "CAN/MAN customer: Send email to CCC.ChargebackEscalations@bmo.com with Subject: 'CAN/MAN Chargeback'. Include: Card Number, Name, Preferred Language (Cantonese/Mandarin), Date and time of the call, Nature of the call escalation, Preferred time for call back. Memo NAMD/AAME screen: 'email sent for can/man chargeback call back'. End the call.",
  "dependencies": ["step1_decide_caller_type"],
  "inputs": [],
  "inputs_from_dependencies": {
    "step1_decide_caller_type": ["caller_type_classification"]
  },
  "outputs": ["escalation_email_sent", "account_memoed"],
  "category": "Information Processing",
  "step_number": 1,
  "segment_id": 2,
  "is_terminal": true,
  "external_references": []
}
```

### Subtask: `step2_review_account`

```json
{
  "name": "step2_review_account",
  "description": "Review statements/recent transactions on all accesses for merchant credit(s). Review IACT/IAPS on TS2 and NSTL/NTXD on NCCS. If credit(s) appear, probe to determine if any full or partial credits from the merchant resolved the situation.",
  "dependencies": ["step1_decide_caller_type"],
  "inputs": ["card_number"],
  "inputs_from_dependencies": {
    "step1_decide_caller_type": ["caller_type_classification", "caller_authorized_access_scope"]
  },
  "outputs": ["merchant_credits_status", "credits_resolution_status"],
  "category": "Information Processing",
  "step_number": 2,
  "segment_id": 2,
  "is_terminal": false,
  "external_references": []
}
```

### Subtask: `step2_decide_credits_resolve`

```json
{
  "name": "step2_decide_credits_resolve",
  "description": "Determine if merchant credit(s) resolve the customer's situation. If credit(s) do not appear OR appear but do not resolve the situation, proceed to Step 3. If credit(s) appear and situation is resolved, close by asking: 'Were we able to address your concerns regarding the transaction, today?' END.",
  "dependencies": ["step2_review_account"],
  "inputs": [],
  "inputs_from_dependencies": {
    "step2_review_account": ["merchant_credits_status", "credits_resolution_status"]
  },
  "outputs": ["credits_resolve_decision"],
  "category": "Decision",
  "step_number": 2,
  "segment_id": 2,
  "is_terminal": false,
  "external_references": []
}
```

### Subtask: `step2_end_resolved`

```json
{
  "name": "step2_end_resolved",
  "description": "Credits appear and situation is resolved. Close by asking customer: 'Were we able to address your concerns regarding the transaction, today?' End the call.",
  "dependencies": ["step2_decide_credits_resolve"],
  "inputs": [],
  "inputs_from_dependencies": {
    "step2_decide_credits_resolve": ["credits_resolve_decision"]
  },
  "outputs": ["call_closed_resolved"],
  "category": "Information Processing",
  "step_number": 2,
  "segment_id": 2,
  "is_terminal": true,
  "external_references": []
}
```

---

## Step 3 Result — Edges (Segment 2 only)

```json
[
  {
    "from": "step1_authenticate_caller",
    "to": "step1_decide_caller_type",
    "condition": null,
    "edge_type": "sequential"
  },
  {
    "from": "step1_decide_caller_type",
    "to": "step2_review_account",
    "condition": "Caller is Primary, Co-borrower, POA, or Authorized User/Signer (on their own access)",
    "edge_type": "conditional"
  },
  {
    "from": "step1_decide_caller_type",
    "to": "step1_end_us_authorized_user",
    "condition": "Caller is US Consumer account - Authorized User",
    "edge_type": "conditional"
  },
  {
    "from": "step1_decide_caller_type",
    "to": "step1_end_can_man_escalation",
    "condition": "Caller is CAN/MAN customer",
    "edge_type": "conditional"
  },
  {
    "from": "step2_review_account",
    "to": "step2_decide_credits_resolve",
    "condition": null,
    "edge_type": "sequential"
  },
  {
    "from": "step2_decide_credits_resolve",
    "to": "step3_review_transaction",
    "condition": "Credit(s) do not appear OR do not resolve the situation",
    "edge_type": "conditional"
  },
  {
    "from": "step2_decide_credits_resolve",
    "to": "step2_end_resolved",
    "condition": "Credit(s) appear and situation is resolved",
    "edge_type": "conditional"
  }
]
```

---

## Step 5 Result — Hybrid Diagram (Segment 2 only)

### Mermaid Flow Diagram

```mermaid
graph TD
    classDef humanInput fill:#E8F5E9,color:#000,stroke:#4CAF50
    classDef infoProc fill:#E3F2FD,color:#000,stroke:#2196F3
    classDef decision fill:#FFF9C4,color:#000,stroke:#FFC107
    classDef terminal fill:#FFCDD2,color:#000,stroke:#F44336

    S1([Step 1: Authenticate Caller]):::humanInput
    S1D{Step 1: Caller Type?}:::decision
    S1_END1((END: US Auth User — Need Primary)):::terminal
    S1_END2((END: CAN/MAN — Email Escalation)):::terminal
    S2[Step 2: Review Account for Credits]:::infoProc
    S2D{Credits Resolve?}:::decision
    S2_END((END: Resolved)):::terminal

    S1 --> S1D
    S1D -->|"Primary / Co-borrower / POA / Auth User own access"| S2
    S1D -->|"US Consumer — Auth User"| S1_END1
    S1D -->|"CAN/MAN customer"| S1_END2
    S2 --> S2D
    S2D -->|"Credits don't resolve"| S3["Step 3: Review Transaction →"]
    S2D -->|"Credits resolve"| S2_END
```

### Node Specification Catalog

> **Validation guide:** Cross-reference each row's `Diagram ID` against the diagram above. Verify (1) description matches the SOP, (2) inputs/outputs are correctly mapped, (3) dependencies are accurate, (4) external references are complete.

#### Segment 2 — Authentication & Account Review (Steps 1–2)

| # | Diagram ID | Node ID | Category | END? | Description | Inputs | Dependencies → Inherited Outputs | Outputs | External References |
|---|------------|---------|----------|------|-------------|--------|----------------------------------|---------|---------------------|
| 1 | S1 | `step1_authenticate_caller` | Human Input | No | Authenticate the caller using JA0628 - Authentication Process Matrix. Verify the caller's identity before proceeding with any dispute-related actions. | customer_call, account_number | *(root node — no dependencies)* | caller_identity_verified | JA0628 |
| 2 | S1D | `step1_decide_caller_type` | Decision | No | Determine the caller type and route accordingly. Caller types: (1) Primary, Co-borrower, Power of Attorney (POA) - proceed to Step 2. (2) US Consumer account - Authorized User - tell customer we need Primary or Co-borrower, END. (3) Authorized User/Signer - can request chargeback on their own access only; if request is on another access, advise only Primary/Co-borrower can make that request. (4) CAN/MAN customer - send email to CCC.ChargebackEscalations@bmo.com with subject 'CAN/MAN Chargeback', include card number, name, preferred language, date/time, nature of call, preferred callback time; memo NAMD/AAME screen, END. | — | step1_authenticate_caller → caller_identity_verified | caller_type_classification, caller_authorized_access_scope | — |
| 3 | S1_END1 | `step1_end_us_authorized_user` | Info Processing | Yes | US Consumer account Authorized User: Tell customer we need to speak with the Primary or Co-borrower. End the call. | — | step1_decide_caller_type → caller_type_classification | call_closed_need_primary | — |
| 4 | S1_END2 | `step1_end_can_man_escalation` | Info Processing | Yes | CAN/MAN customer: Send email to CCC.ChargebackEscalations@bmo.com with Subject: 'CAN/MAN Chargeback'. Include: Card Number, Name, Preferred Language (Cantonese/Mandarin), Date and time of the call, Nature of the call escalation, Preferred time for call back. Memo NAMD/AAME screen: 'email sent for can/man chargeback call back'. End the call. | — | step1_decide_caller_type → caller_type_classification | escalation_email_sent, account_memoed | — |
| 5 | S2 | `step2_review_account` | Info Processing | No | Review statements/recent transactions on all accesses for merchant credit(s). Review IACT/IAPS on TS2 and NSTL/NTXD on NCCS. If credit(s) appear, probe to determine if any full or partial credits from the merchant resolved the situation. | card_number | step1_decide_caller_type → caller_type_classification, caller_authorized_access_scope | merchant_credits_status, credits_resolution_status | — |
| 6 | S2D | `step2_decide_credits_resolve` | Decision | No | Determine if merchant credit(s) resolve the customer's situation. If credit(s) do not appear OR appear but do not resolve the situation, proceed to Step 3. If credit(s) appear and situation is resolved, close by asking: 'Were we able to address your concerns regarding the transaction, today?' END. | — | step2_review_account → merchant_credits_status, credits_resolution_status | credits_resolve_decision | — |
| 7 | S2_END | `step2_end_resolved` | Info Processing | Yes | Credits appear and situation is resolved. Close by asking customer: 'Were we able to address your concerns regarding the transaction, today?' End the call. | — | step2_decide_credits_resolve → credits_resolve_decision | call_closed_resolved | — |

### Edge Specification Table

> **Validation guide:** Verify each edge matches the branching logic in the SOP. Each row maps to an arrow in the diagram. Sequential = unconditional flow. Conditional = decision branch. Reference = contextual link (dashed arrow).

| # | From (Diagram ID) | From Node ID | To (Diagram ID) | To Node ID | Edge Type | Condition |
|---|-------------------|--------------|-----------------|------------|-----------|-----------|
| 1 | S1 | step1_authenticate_caller | S1D | step1_decide_caller_type | sequential | — |
| 2 | S1D | step1_decide_caller_type | S2 | step2_review_account | conditional | Caller is Primary, Co-borrower, POA, or Authorized User/Signer (on their own access) |
| 3 | S1D | step1_decide_caller_type | S1_END1 | step1_end_us_authorized_user | conditional | Caller is US Consumer account - Authorized User |
| 4 | S1D | step1_decide_caller_type | S1_END2 | step1_end_can_man_escalation | conditional | Caller is CAN/MAN customer |
| 5 | S2 | step2_review_account | S2D | step2_decide_credits_resolve | sequential | — |
| 6 | S2D | step2_decide_credits_resolve | S3 | step3_review_transaction | conditional | Credit(s) do not appear OR do not resolve the situation |
| 7 | S2D | step2_decide_credits_resolve | S2_END | step2_end_resolved | conditional | Credit(s) appear and situation is resolved |

---

## Key Patterns Illustrated

### Pattern 1: If/Then Table → Decision Node

The Step 1 caller-type table becomes:
- One Decision node (`step1_decide_caller_type`) with 3+ conditional outgoing edges
- Each table row maps to either a terminal END node or an edge to the next step

### Pattern 2: END Markers → Terminal Nodes

Each `END` in the SOP becomes a subtask with `is_terminal: true` and descriptive outputs:
- `step1_end_us_authorized_user` — outputs `["call_closed_need_primary"]`
- `step1_end_can_man_escalation` — outputs `["escalation_email_sent", "account_memoed"]`

### Pattern 3: Cross-Segment Edges

The edge from `step2_decide_credits_resolve` to `step3_review_transaction` crosses from Segment 2 into Segment 3. During aggregation, this edge connects the two segment sub-graphs.

### Pattern 4: Preserving Operational Detail

Notice how `step1_end_can_man_escalation` preserves the exact email address, subject line format, and required email fields from the SOP. This level of detail is essential — the structured representation must be actionable, not just a summary.

### Pattern 5: Hybrid Diagram Cross-Referencing

The hybrid format links three artifacts via **Diagram IDs** (e.g., `S1`, `S1D`, `S2_END`):
- The **Mermaid diagram** uses Diagram IDs as node labels for visual flow validation
- The **Node Catalog** maps each Diagram ID to its full JSON node fields for content validation
- The **Edge Table** uses Diagram IDs alongside Node IDs for edge/condition validation

A human validator can: (1) scan the diagram for structural correctness, (2) go row-by-row in the Node Catalog to verify descriptions/I/O against the SOP, (3) check the Edge Table to confirm all branching conditions are accurate and complete.
