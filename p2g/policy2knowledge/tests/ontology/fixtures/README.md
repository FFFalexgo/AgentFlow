# Development fixtures

Synthetic schema-2.5 extraction results for offline tests and demos. Not real policies, not real extraction output.
Regenerate with `python p2g/policy2knowledge/tests/ontology/fixture_builder.py`; do not edit by hand.

- `dev-policy-a`, `dev-policy-b`: Stages 1–4 (profiles, alignment, patterns, draft build).
- `dev-policy-c`: Stage 5 document alternatives — Option 1: NOA alone needs a single income source, the sibling Paystub
  has no restriction; multiple sources: NOA with the corresponding PITR, or NOA with a Paystub (no PITR on that path).
- `dev-policy-d`: Stage 5 shared guard — a T4 or a Paystub, both must cover the most recent 12 months.
- `stage5/probes.json` (`ontology-probes/1.0`): development probes with reviewed expected answers for C and D.
- `stage5/decisions-v1.json` (`ontology-review-decisions/1.0`): the approvals the first (cold-start) release needs offline.

Revised variants (threshold revisions, a dropped guard, policy E with a new alias) are built by the tests from the same
functions; they are not committed.
