# Generate predefined memory variables

## Objective

Define the policy-specific variables that must exist in `memory.md` before execution begins.

## Selection rules

- Derive variables from `policy.md`, using the legacy `initial_state`, inputs, and outputs only as discovery aids.
- Include a variable when the policy defines a fact or value that nodes must reuse across execution.
- Give each variable one canonical identifier, a precise definition including units when relevant, one scope, and every supporting SOPStruct segment ID.
- Use `Execution` scope for one value shared by the execution.
- Use `Document ID`, `Subject ID`, or another explicit indexing scope when the value repeats.
- Deduplicate aliases by meaning and scope.

## Exclusions

- Do not create variables for legacy accumulators such as `results_after_*`.
- Do not create variables for node outcomes, pass/fail status, evidence, retries, errors, tool calls, approvals, or routing.
- Do not copy policy-reference values such as annual caps into memory when they should be resolved through approved knowledge.
- Do not predefine temporary calculations that are not reused by another node.
- Do not invent a variable when the policy does not establish its meaning.

## Validation

- Every variable name must be unique.
- Every segment ID must exist in `context.segment_catalog`.
- Every node-required reusable fact must have a predefined variable or an explicit review note explaining why agent working memory is sufficient.
- The generated template must contain empty value areas. Runtime values are never written during adaptation.
