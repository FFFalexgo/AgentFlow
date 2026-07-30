# Adapt routing

## Objective

Translate the reconciled legacy topology conservatively into current `next` arrays and Decide `branches`.

## Rules

1. Preserve sequential ordering unless the policy directly contradicts it or removal requires bypassing a node.
2. For Observe and Process nodes, use `routing.next`.
3. For Decide nodes, use `routing.branches`.
4. Derive stable snake-case branch keys from policy-supported semantic outcomes, not destination node names.
5. Put the full outcome meaning in each branch `description`.
6. Use an empty successor array for a terminal route.
7. Collapse a terminal legacy node when it only restates a Decide outcome and performs no independent action.
8. When removing a node from a chain, connect its retained predecessor to its retained successor only when that preserves the legacy and policy meaning.
9. Do not make the agent return or choose a next-node ID. It returns the semantic outcome; deterministic routing selects the branch.
10. Record material changes in `topology_notes`.

## Conservative adapter boundary

The adapter is not the native graph redesign system. Do not introduce concurrency, new joins, or optimized topology merely because the current schema supports them. Preserve a safe legacy chain unless conversion or source fidelity requires a change.
