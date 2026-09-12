# Fixture: `partial_paystub_check`

Executor policy-graph package generated from [`policy/partial_paystub_check.md`](../../policy/partial_paystub_check.md) with the `policy2graph` skill. Used as a test/demo fixture for the executor.

This README lives **outside** `package/` on purpose: node and hook agents only ever see the package directory, so keeping author notes here avoids leaking them into agent context.

## Layout

```text
fixtures/partial_paystub_check/
├── README.md                    # this file (not shipped, not agent-visible)
├── package/                     # the executor-loadable package (PolicyGraph.load)
│   ├── graph.json               # compiled graph (5 nodes, linear)
│   ├── memory.md                # runtime memory template + predefined variables
│   ├── overlay.json             # human-owned overlay (currently empty)
│   ├── policy.md                # preserved source policy
│   ├── hooks/
│   │   └── paystub_ingest.py    # PreRunHook (present, but NOT wired in overlay — see Loose ends)
│   └── resources/
│       └── EI.csv               # CRA EI annual limits, mounted read-only at /resources
└── artifacts/                   # audit only; executor never reads these
    ├── prepare-context.json
    ├── authoring-plan.json      # source of truth for the graph — edit here, then recompile
    ├── generation-report.json
    └── graph-review.md          # Mermaid route view + node/branch/memory catalogs
```

## Identity

- `graph_id` / `policy_id`: `partial_paystub_check` (derived from the policy title/filename, since the frontmatter comment banner blocks H1 auto-derivation).
- `graph_version`: `1.0.0`, `lifecycle_status`: `generated`.

## Graph shape

Linear chain, no Decide nodes (every rule is a pass/fail finding that does not change routing). Findings are reported in each node's `summary`; process/observe nodes do not set an `outcome`.

`check_current_base_pay` → `check_current_gross_pay` → `extract_expected_fields` (observe) → `check_numerical_field_content` → `check_ei_annual_limit` (terminal)

| Segment | Nodes |
| --- | --- |
| `pay_calculations` | `check_current_base_pay`, `check_current_gross_pay` |
| `field_extraction` | `extract_expected_fields`, `check_numerical_field_content` |
| `government_deduction_caps` | `check_ei_annual_limit` |

Predefined runtime memory variables (document scope), captured by `extract_expected_fields` and consumed by `check_ei_annual_limit`: `current_ei`, `year_to_date_ei`.

See [artifacts/graph-review.md](artifacts/graph-review.md) for the full route diagram and catalogs.

## Data flow at runtime

- **Paystub** → supplied as a run-request document, mounted at `/request`; read directly by `extract_expected_fields`.
- **CRA EI cap table** → `package/resources/EI.csv`, mounted read-only at `/resources`; the EI node reads the applicable annual cap for the pay date.
- The `input/` / `supporting_data/` folders are **not** runtime dependencies; they only stage source CSVs and sample paystubs.

## Regenerating

```sh
# from repo root; PYTHONPATH=src lets the skill script import executor.validation
PYTHONPATH=src .venv/bin/python .agents/skills/policy2graph/scripts/policy_graph.py \
  compile --context fixtures/partial_paystub_check/artifacts/prepare-context.json \
          --plan    fixtures/partial_paystub_check/artifacts/authoring-plan.json
PYTHONPATH=src .venv/bin/python .agents/skills/policy2graph/scripts/policy_graph.py \
  validate --package fixtures/partial_paystub_check/package
```

Caveats:

- Edit graph content in `artifacts/authoring-plan.json`, not `graph.json` — `compile` overwrites `graph.json`.
- `compile` **regenerates `overlay.json` and `memory.md`**; `hooks/` and `resources/` are left untouched. Any hook wiring in the overlay must be re-added after a recompile.
- `prepare` derives the id from the title/filename; pass `--policy-id` if you want a different id.

## Human-owned wiring (overlay + hook, not the graph)

The graph is skill-generated; the following live only in human-owned files (`overlay.json`, `hooks/`) and must be re-applied after any recompile, which regenerates the overlay:

- **Pre-run hook wired** in `overlay.json` (`hooks.pre_run` → `hooks/paystub_ingest.py:PreRunHook`). It reads the paystub image up front and writes `current_ei` and `year_to_date_ei` into the predefined memory variables. It also extracts the Payment Date and records it as a `payment_date` structured variable under `## Agent working memory` — deliberately *not* a predefined variable, since `payment_date` is intentionally kept out of the graph/memory template.
- **EI resource guidance** added as `overlay.json` node guidance on `check_ei_annual_limit`, pointing the node at `/resources/EI.csv` (match the pay date's year; use `Maximum annual employee premium` as the cap). The AI-generated graph prompt is unchanged.

## Loose ends to decide

- **`payment_date` is working-memory only.** By design it is not a predefined variable; the hook writes it under Agent working memory and the EI node reads it there (or re-derives it). If it should be durable predefined state, that belongs in a deliberate policy2graph regeneration, not a hand edit.

