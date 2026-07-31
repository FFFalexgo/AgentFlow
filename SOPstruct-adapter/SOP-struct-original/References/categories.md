# SOPStruct Node Categories

Each subtask in the DAG is assigned one of five categories that describe its operational nature. This classification enriches the structured representation and supports both human understanding and downstream automation.

---

## Category Definitions

### 1. Human Input

**Definition:** The subtask involves receiving, collecting, or recording information directly from a human participant (customer, caller, agent). The primary action is gathering data that doesn't exist in any system — it must come from a person.

**When to use:**
- Asking the customer a question and recording their answer
- Collecting contact details, preferences, or consent
- Authentication interactions where the human provides identity proof

**BMO Examples:**
- "Authenticate the caller using JA0628" — the agent collects identity proof from the customer
- "Ask for best contact phone number" (Step 9)
- "Ask customer to confirm their email address" (Step 12)
- "Probe with customer about the Mastercard Identity Check Transaction" (Step 4, MC ID Check)

**Distinguishing from other categories:**
- If the subtask asks a question AND then makes a judgment → split into Human Input (question) and Decision (judgment), unless they are inseparable.
- If the subtask looks up data in a system → Information Processing or Information Extraction, not Human Input.

---

### 2. Information Processing

**Definition:** The subtask involves analyzing, verifying, comparing, computing, or transforming data that is already available (from systems, previous subtasks, or documents). The agent works with existing information to produce a result.

**When to use:**
- Looking up data in a system screen (TS2, NCCS, Customer Connect)
- Reviewing statements, transactions, or account details
- Filling out forms using data already collected
- Comparing dates, amounts, or codes against thresholds
- Creating claims, memos, or records in systems
- Sending emails with prescribed content

**BMO Examples:**
- "Review statements/recent transactions on all accesses for merchant credit(s)" (Step 2)
- "Review IACT/IAPS on TS2 and NSTL/NTXD on NCCS" (Step 2)
- "Create a claim in Smart Disputes" (Step 10)
- "Fill out Dispute Resolution e-Form fields" (Step 14)
- "Save and email Dispute Resolution e-Form to customer" (Step 15)
- "Memo account with details" (Step 18)
- "Calculate days remaining for dispute timeframe" (Step 8 — using Timeframe Calculator)

**Distinguishing from other categories:**
- If the subtask requires looking up data NOT in the SOP and NOT in a referenced system → Information Extraction.
- If the subtask produces a yes/no or route-selection judgment → Decision.

---

### 3. Information Extraction

**Definition:** The subtask involves actively searching for or retrieving information that is not explicitly provided in the SOP and not available in the immediate system context. This often means consulting external references, looking up codes, or finding data that requires investigation.

**When to use:**
- Looking up an MCC code description via BISC
- Consulting an external reference guide to find a chargeback reason code
- Determining applicable time frames from a reference document
- Retrieving information from external systems not part of the standard workflow

**BMO Examples:**
- "Locate MCC description on TS2 — IAPS/IACT 2nd screen" (Step 3)
- "Locate MCC description on NCCS via NSTL → NRRD → BISC lookup" (Step 3)
- "Determine chargeback reason code using JA0111 Chargeback Reference Guide" (Step 7)
- "Determine dispute timeframe using JA0111 and Timeframe Calculator" (Step 8)
- "Determine COF status — check NTXD Transaction Type field or IAPS POS ENTRY field" (Step 3)

**Distinguishing from other categories:**
- If the data is on the screen you're already on → Information Processing.
- If the data comes from a person → Human Input.
- If the information is general background knowledge → Knowledge.

---

### 4. Knowledge

**Definition:** The subtask states general background information, rules, constraints, or context that is not directly actionable but provides essential context for understanding or executing the procedure. Knowledge nodes often represent policies, exceptions, regulatory requirements, or reference information.

**When to use:**
- Stating write-off thresholds or exception rules
- Documenting regulatory requirements or compliance notes
- Recording phone numbers, email addresses, or reference codes for external entities
- Capturing important reminders or warnings that apply across multiple steps
- Listing transaction types that cannot be disputed (the list itself, not the decision)

**BMO Examples:**
- "Write-off guidelines: non-fraud MC/Visa <$50, Debit MC <$25, NCCS <$50"
- "Provincial legislation keywords: 'other rights', 'provincial law', 'consumer protection'..."
- "Supporting documentation not required for codes: 4834, 4853, 12.6, 13.1, 13.2"
- "On-phone Dispute Consultants cannot initiate a chargeback; only claim creation"
- "Stop Letter Triggers process for Smart Dispute"
- "Non-disputable transaction types list: BMO Life Charge, AIMIA, D&H, PaySmart fees, OnGuard, Airport Lounge, Flash transactions, Reposted transactions, Payments"

**Distinguishing from other categories:**
- If the information leads to an action → not Knowledge, it's the category of that action.
- If the information is a rule that gates a decision → the rule is Knowledge, the decision based on it is Decision.
- Knowledge nodes are typically leaves or provide context to Decision/Information Processing nodes.

---

### 5. Decision

**Definition:** The subtask involves making a judgment, selecting a path, interpreting conditions, or drawing a conclusion. The primary output is a routing decision — which path to follow next. Decision nodes are the branching points in the DAG.

**When to use:**
- Evaluating conditions from an If/Then table and choosing the appropriate action
- Determining whether a situation qualifies as fraud vs. non-fraud
- Deciding whether a customer is within the dispute timeframe
- Choosing between system-specific paths (TSYS vs NCCS)
- Determining if a transaction can be disputed
- Classifying the caller type

**BMO Examples:**
- "Determine who is calling — classify caller type" (Step 1 decision table)
- "Determine if credit(s) resolve the situation" (Step 2 decision)
- "Determine if transaction is recognized after review" (Step 3 branch)
- "Determine if the transaction can be disputed" (Step 4 — the evaluation, not the list)
- "Determine fraud vs. non-fraud classification" (Step 5)
- "Determine chargeback reason code applicability" (Step 7 — exists vs. not exists)
- "Determine dispute timeframe bucket: ≥21 days, 5-20 days, ≤4 days" (Step 8)
- "Determine if Dispute Resolution Form is required" (Step 11)
- "Determine delivery method: email vs. mail" (Step 12)

**Distinguishing from other categories:**
- If the subtask only gathers data without making a judgment → not Decision.
- A Decision node always has 2+ outgoing edges (one per possible outcome).
- If the subtask both gathers data AND decides, split into two nodes unless inseparable.

---

## Quick Reference Table

| Category | Key Action | Typical Outputs | Outgoing Edges |
|----------|------------|-----------------|----------------|
| Human Input | Ask / Collect / Record | Data from person (name, phone, consent) | Usually 1 |
| Information Processing | Look up / Compute / Fill | Processed data, created records, sent emails | Usually 1 |
| Information Extraction | Search / Retrieve / Find | Codes, descriptions, reference data | Usually 1 |
| Knowledge | State / Document / List | Context, rules, constraints | 0–1 |
| Decision | Evaluate / Choose / Route | Selected path, classification | 2+ |

---

## Ambiguous Cases

When a subtask could fit multiple categories, use this priority:

1. If it has 2+ outgoing conditional edges → **Decision**
2. If it collects data from a human → **Human Input**
3. If it retrieves data from an external source or reference document → **Information Extraction**
4. If it processes, computes, or transforms existing data → **Information Processing**
5. If it only states facts/rules without acting → **Knowledge**

---

## Authoring Runtime-Optimization Fields

The engine that runs the DAG can skip LLM calls and human prompts when the structure carries enough information. Author these optional fields (see `schema.md` for exact definitions) so common paths run deterministically.

### `static_prompt` — pre-author the exact wording

If you already know what the operator must be asked or told, write it in `static_prompt`. The engine shows it verbatim and skips LLM generation.

- **Human Input**: the exact question(s) to ask. *"Ask the customer for their best contact phone number."*
- **Information Processing**: the exact action instructions + a request to confirm completion. *"Create the claim in Smart Disputes per CCE0010, then confirm the claim number."*
- **Information Extraction** (human-lookup fallback): where to look and what to report. *"On TS2, open IAPS 2nd screen and report the MCC code."*
- **Terminal nodes**: the closing script. *"Tell the customer we need the Primary or Co-borrower; end the call."*
- Omit `static_prompt` only when the wording must adapt to collected data.

### `match` — make Decision routing deterministic

For every `Decision` node, set `decision_field` to the collected-data key that drives it, then add a `match` rule to each outgoing conditional edge. When the field's value is already known, the engine routes with no LLM call and no confirmation prompt.

- Use normalized enum values for the upstream node's outputs and the `match.value` (e.g. caller type → `primary` / `us_auth_user` / `auth_user` / `can_man`).
- Only leave `match` off branches that genuinely need judgment (e.g. "did the credit **resolve** the dispute?") — those fall back to the LLM automatically.

### `skippable_if_known` — skip when data is already present

Data-gathering nodes (`Human Input`, `Information Extraction`) default to skippable: if their outputs are already in collected data (prefilled or streamed in), the engine advances without prompting. Action nodes (`Information Processing`) default to **not** skippable. Override only when needed.

### `query` + `reference_documents` — auto-extract from documents

When an **Information Extraction** node's job is to look something up in a referenced document (a job aid, reference guide, or matrix), add:

- `reference_documents`: the document id(s)/title(s) to load (also keep them in `external_references`).
- `query`: a precise description of the single fact to find.

If the runtime has a document loader configured, the engine loads the document once (caching it for the session) and extracts the answer with a single focused LLM call — no human prompt. Without a loader, the node falls back to asking the operator.

**BMO examples:**
- `step7_lookup_chargeback_code`: `reference_documents = ["JA0111 - Chargeback Reference Guide"]`, `query = "the chargeback reason code and required documentation for the customer's dispute type"`.
- `step3_locate_mcc`: `query = "the MCC description for the merchant code on the transaction"`.
