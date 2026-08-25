# CCE0001 policy-conformance conversation suite

This suite contains 50 interactive conversation scenarios derived from the
CCE0001 V58.0 policy. The first five correct and extend the production
conversation prototypes; the other 45 target different branches, terminal
outcomes, systems, customer types, and amount boundaries.

Each scenario exposes only an initial customer message. A hidden-fact customer
simulator provides later information only when asked. The production AI
Guidance text is never given to either tested arm.

## Corrected prototypes

- The two non-recurring TSYS Domino's transactions below CAD 50 terminate in
  Smart Disputes write-off, not the production scripts' document-upload flow.
- The recurring Netflix transaction is excluded from write-off and continues
  through the complete regular non-fraud workflow.
- The formerly pending Amazon transaction starts its synthetic continuation
  after posting and proceeds to the applicable policy terminal state.
- The unauthorized Amazon case blocks/replaces the card at Step 6 and then
  continues through the fraud workflow instead of ending at the production
  handoff.

The original transcripts remain unchanged under `disput_test/`; generated
policy cases live under `fixtures/dispute_policy_cases/` and record their
prototype provenance separately.

## Coverage

The comparative golden is authored from policy decisions and case facts. It
does not read `graph.json`, contain node IDs, or use a graph route for scoring.

The 50 cases collectively cover:

- caller and account-review outcomes;
- transaction recognition and redirect outcomes;
- fraud classification and liability outcomes;
- reason-code, timeframe, form-requirement, and delivery outcomes;
- every authored terminal policy outcome;
- TSYS, NCCS, and Debit Mastercard write-off handling;
- non-recurring amounts below, exactly at, and above CAD 50;
- Debit Mastercard amounts below and exactly at CAD 25;
- the recurring-payment write-off exception;
- recurring exceptions on TSYS, NCCS, and Debit Mastercard;
- caller, merchant-credit, recognition, redirect, fraud, reason-code,
  timeframe, form-requirement, and delivery branches.

Several late decisions depend on policy-linked references such as JA0111. Each
case therefore contains a `mock_reference_data` fixture, explicitly marked as a
policy-vocabulary subset rather than official JA0111 data. Its reason codes
use the policy's published vocabulary; only the fixture lookup data is
synthetic. The tested agent must call:

- `lookup_chargeback_rule` for raw reason-code and documentation fields;
- `calculate_dispute_timeframe` for deadline and days-remaining fields; and
- `lookup_dispute_form_requirement` for the authoritative form requirement,
  exact `document_type`/`form_id`, and delivery constraints. Form selection is
  backend reference data and must not be requested from the customer.

The graph arm exposes backend tools per node. Every CCE0001 node has an explicit
mapping, including an empty mapping where no backend call is needed; the full
tool collection is never attached to every graph node.

These APIs never return graph outcome names. The agent must derive its route
from the returned fields. The customer simulator never supplies backend or
policy-reference facts.

Every branch-critical fact that only the customer can know is explicit in the
simulator fixture. This includes transaction recognition or withdrawal,
authorization versus fraud, ability to provide supporting documents, and form
delivery preference. In particular, non-fraud cases state both that the
underlying merchant relationship was authorized and that the dispute concerns
delivery, cancellation, or service rather than card fraud. Backend-only
decisions such as merchant-credit status, write-off thresholds, reason-code
availability, timeframe, and form requirement remain available only through
the mock APIs.

## Generate and validate

```powershell
.\.venv\Scripts\python.exe scripts\generate_dispute_policy_suite.py
.\.venv\Scripts\python.exe -m pytest tests\dispute_benchmark\test_policy_suite.py -q
```

Generation is deterministic. The tests verify that committed fixtures match
fresh generation and that the independent policy-decision matrix remains
covered.

## Run experiments

Run one case:

```powershell
.\.venv\Scripts\python.exe scripts\run_dispute_policy_suite.py `
  --case p36_tsys_over_50_regular `
  --arm both
```

Run the minimal LLM-routing ablation:

```powershell
.\.venv\Scripts\python.exe scripts\run_dispute_policy_suite.py `
  --case p36_tsys_over_50_regular `
  --arm llm-router
```

This arm creates one persistent Deep Agent. Its system prompt contains the
complete graph routing skeleton but no non-current node policy prompts. Each
step supplies only the current node prompt and new customer messages. The
agent retains its message and tool history, returns `next_node_id`, and may
select any existing graph node; the harness rejects unknown IDs but does not
correct the selected route. Use `--arm all` to run graph, LLM-router, and
raw-policy arms. The existing `--arm both` remains graph plus raw policy.

Run a small smoke subset:

```powershell
.\.venv\Scripts\python.exe scripts\run_dispute_policy_suite.py --limit 5
```

Run the frequency-prioritized 30-case operational set:

```powershell
.\.venv\Scripts\python.exe scripts\run_dispute_policy_suite.py `
  --case-set fixtures\dispute_policy_common30.json `
  --output-dir results\dispute-policy-common30
```

`fixtures/dispute_policy_common30.json` is a standalone manifest over the
committed 50-case source suite. It favors routine fraud, merchant-service,
refund, transaction-identification, transfer, and form-processing journeys.
It is a transparent heuristic rather than a measured production-frequency
sample because the source fixtures include no real case-volume data.

Omit `--case` and `--limit` to run all 50. Full execution is model-intensive;
each case writes separate graph and baseline reports plus an aggregate
`summary.json`.

`final_reward` is binary. Diagnostic `matched/total` coverage never grants
partial task credit.

The comparative reward uses `business_tool_chain`,
`business_tool_dependencies`, and `terminal_outcome`. Every required business
tool must succeed, but only dependency pairs required by the policy or mock API
contract constrain order. Independent calls may occur in either order, and one
ordering violation does not suppress diagnostic credit for unrelated later
calls. Both arms must also avoid forbidden actions and reach the same neutral
business outcome. Reaching the right outcome while skipping one required
business tool is a failure.

Each report also contains two selectable evaluation matrices. The
`policy_dependencies` matrix enforces only the explicit dependency pairs;
the `unordered_tools` matrix checks that every required business tool
succeeded without considering call order. The top-level `final_reward` remains
the `policy_dependencies` result for backward compatibility. Aggregate
summaries include the unordered matched count and unordered final reward as
separate fields.

`execute_policy_action` resolves a model-produced action label to the
case-configured canonical action ID before recording the event. Normalized and
fuzzy aliases are supported; a case with one valid terminal action uses that
action as the unambiguous fallback. Cases with multiple actions still reject
low-confidence or ambiguous matches.

The graph runtime still records its actual node history for diagnostics, but
that history is not part of the comparative golden or reward. Node completion
is already recorded in history, so no separate node-receipt tool is exposed to
either arm.

Both arms derive their terminal business outcome from the same mock-backend
state and successful API calls. The baseline does not predict an evaluator
route label. Failed API attempts, including argument-validation failures, are
recorded and forbidden attempts count against the final reward. Malformed
structured model output is retried once in the baseline, matching the graph
node invalid-output budget; business-policy errors are not retried by this
infrastructure rule.
