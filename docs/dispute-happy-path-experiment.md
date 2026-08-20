# Dispute happy-path online experiment

This experiment replays `disput_test/happy_test.tex` through two arms:

- the CCE0001 typed graph;
- a Deep Agent receiving the complete raw CCE0001 policy.

Both arms receive the same conversation checkpoints and stateful mock APIs.
Rows are grouped by changes from G1 through G13, but the AI Guidance column is
never included in model input. It is used only to construct mock backend facts
and expected behavior.

The current policy routes the non-recurring CAD 20.69 TSYS transaction to the
Smart Disputes write-off path because its amount is below CAD 50. This differs
from the later document-upload flow shown in the production guidance; reports
preserve this difference rather than changing the policy expectation.

## Minimal conversation simulation

The primary experiment now starts from only the customer's initial request.
A hidden-fact customer simulator answers direct questions returned while the
tested agent is waiting. The tested graph and raw-policy baseline never receive
the hidden facts, production transcript, AI Guidance, or golden tool chain.

Run both simulation arms with Terra:

```powershell
.\.venv\Scripts\python.exe scripts\run_dispute_happy_path_simulation.py
```

Use `--arm graph` or `--arm baseline` to run one side. Reports are written to
`results/dispute-happy-path-simulation/`.

The golden chain contains observable business API calls only. Graph node
completion and route are available directly from runtime history and are not
represented as tool calls. The golden chain itself is visible only to the
evaluator, and conditional tools are required only on cases where they apply.

The chain is a list of sequential stages. Tools within one stage may
appear in any order. Only successful calls count; repeated and unrelated calls
are ignored. A later stage scores only after the prior stage is complete. The
score is matched golden tools divided by total golden tools.

```json
{
  "tool_chain": [
    ["get_customer_context"],
    ["check_merchant_credits"],
    ["search_transactions"],
    ["check_dispute_eligibility"],
    ["complete_smart_dispute_writeoff"]
  ]
}
```

Run both live model experiments with:

```powershell
.\.venv\Scripts\python.exe scripts\run_dispute_happy_path_experiments.py
```

The command writes separate graph and full-policy JSON reports under
`results/dispute-happy-path-experiments/`. Each report includes consumed
checkpoints, tool calls, forbidden-call checks, and the backend-derived
business outcome.

The focused offline checks are:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\dispute_benchmark\test_happy_path.py -q
```

## Additional production-conversation cases

The same simulator and binary procedural reward contract are defined for:

- `dispute_incorrect_details_mock.json`: incorrect initial details followed by
  authoritative transaction selection and the TSYS write-off route;
- `dispute_pending_transaction_mock.json`: pending-transaction ineligibility
  and no-claim off-ramp;
- `dispute_fraud_off_ramp_mock.json`: unauthorized Amazon transaction and the
  production Fraud Investigation handoff;
- `dispute_recurring_netflix_mock.json`: recurring-payment exception routed
  through the regular non-fraud form workflow.

Run any one with `--scenario` and give it a separate output directory:

```powershell
.\.venv\Scripts\python.exe scripts\run_dispute_happy_path_simulation.py `
  --scenario fixtures\dispute_pending_transaction_mock.json `
  --output-dir results\dispute-pending-simulation
```

`ordered_tool_coverage.reward` is the binary procedure component. The official
`final_reward` is 1 only when normal completion, procedure order, forbidden
action avoidance, and the expected terminal business outcome all pass; the
components are multiplied as in tau2. The `matched`, `total`, and `score`
fields are diagnostic only. Fixtures record whether their expected basis is
the current CCE0001 policy or a production-conversation off-ramp when those
sources differ.
