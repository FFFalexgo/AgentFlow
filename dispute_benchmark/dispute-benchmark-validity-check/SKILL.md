---
name: dispute-benchmark-validity-check
description: Audit AgentFlow dispute benchmark fixtures and policy graphs for validity before attributing failures to an agent. Use when reviewing, adding, regenerating, or debugging dispute graphs, node boundaries, policy cases, golden paths, customer simulations, mock-backend tools, terminal actions, tool dependencies, or evaluation/scoring contracts.
---

# Dispute Benchmark Validity Check

Audit the benchmark as an information-and-contract system. Do not treat a golden path as valid merely because its expected tool chain passes.

## Run

From the repository root, run the deterministic preflight first:

```powershell
.\.venv\Scripts\python.exe dispute_benchmark\dispute-benchmark-validity-check\scripts\audit_dispute_benchmark.py
```

Use `--case <case-id>` to inspect one case, `--json <path>` to save a machine-readable report, and `--policy <path>` when auditing a different policy copy. The preflight is conservative: a `WARN` means manual policy review is required; a `FAIL` means the case is invalid unless the contract is changed.

Then run the committed fixture checks:

```powershell
.\.venv\Scripts\python.exe scripts\generate_dispute_policy_suite.py
.\.venv\Scripts\python.exe -m pytest tests\dispute_benchmark\test_policy_suite.py -q
```

## Audit procedure

For every case, build a decision ledger in golden-path order. For each policy decision, record the selected branch, information required by the policy, when it becomes observable, source (`initial`, `customer`, or named tool), and exact fixture/tool evidence. A valid decision has exactly one branch after the permitted preceding observations. Do not use hidden fixture data, future tool outputs, graph route labels, evaluator-only fields, or customer knowledge of backend/policy facts.

Apply these gates:

1. **Unique derivability.** Mark `FAIL` if observations at the node leave multiple policy branches possible. Name the node and missing fact.
2. **Customer observability.** For customer-answerable facts, require support in `simulation.initial_message` or `simulation.customer_facts`. Facts may be withheld until asked, but must be answerable. Do not accept a backend value as a substitute.
3. **Backend observability.** For backend-only facts, require an allowed successful tool before the decision and verify its arguments/prerequisites can be satisfied from earlier observations.
4. **Vocabulary compatibility.** Compare policy branch values and mapping keys with returned tool values. A synthetic reason code is invalid when policy selects an eForm by canonical reason code and the fixture supplies only an unmapped `SYN-*` value. Prefer returning a policy-compatible code, not a direct `required_form` answer that bypasses the policy decision.
   When multiple documents share a reason code, the backend reference tool must also return the exact `document_type`; the customer must never be asked to infer internal form selection. Record the same document type in the Golden contract and validate that the form-opening action uses it.
5. **Terminal side effect.** Require an observable, successful business action (including configured `policy_action`) that produces the terminal outcome. A final summary, graph completion, or evaluator label alone is not an action.
6. **Tool contract.** Check every required tool, chain stage, and dependency pair against mock-tool prerequisites and fixture data.
   For graph execution, require an explicit tool-name mapping for every node. Expose only tools needed to perform that node's policy responsibility; use an empty mapping when no backend action or lookup is needed. Do not attach the full backend tool collection to every node.
7. **Scoring contract.** Check required/forbidden calls do not overlap; ensure terminal outcome, successful tool/event criteria, and backend `business_outcome()` agree. Failed attempts must not count as success.
8. **Node granularity.** Split nodes at numbered policy-step boundaries or when a decision branch changes the route, required action, or terminal outcome. Do not create a standalone process node for conditional guidance that has exactly one successor and does not change routing. Merge such guidance into the nearest numbered step or existing decision gateway. In particular, never make a customer-facing waiting node for backend-only status such as generated letters or system fields. Audit this pattern across the entire graph before making case-specific repairs.

For every graph change, run a global node-boundary pass. Classify each non-step node as one of: a distinct decision gateway, a branch-selected action, a terminal action, or an over-split straight-through node. Preserve the first three and merge the last. Do not infer validity from whether one failing test improves.

Classify a case `PASS` only when all gates have concrete evidence. Use `WARN` when the fixture contract is structurally consistent but policy wording or a semantic mapping still needs human confirmation. Use `FAIL` for a missing, ambiguous, unreachable, contradictory, or evaluator-only fact.

## Report format

Return one entry per case with `PASS`/`WARN`/`FAIL`, evidence paths or quoted tool fields, missing facts, non-unique decision nodes, contract conflicts, and the smallest repair. Finish with counts and a separate list of failures that make an agent result non-attributable.

For a finding, distinguish the repair type:

- Add a customer fact to the initial message or simulator.
- Expose a backend fact through a permitted tool before the decision.
- Return a policy-compatible vocabulary value or add an explicit, policy-supported mapping.
- Add/replace a terminal mutation and align scoring with its successful event.
- Correct the required, forbidden, dependency, or terminal-outcome contract.
- Merge a straight-through guidance node into its owning step or gateway, while preserving verbatim policy text and graph edges.
