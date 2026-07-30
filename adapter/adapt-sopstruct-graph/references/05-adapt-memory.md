# Author the memory template

## Objective

Author the policy-specific `memory.md` template directly as Markdown. Memory definitions do not belong in the JSON adaptation plan.

Use this structure:

```markdown
# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: `<execution_id>`
- Graph ID: `<graph_id>`

## Predefined variables

### `<canonical_variable_name>`

Definition: <meaning and unit>

Scope: <scope>

Value:

## Agent working memory
```

Use `Values:` instead of `Value:` when the scope repeats by an identifier. Leave each value area blank. Do not write `_None recorded._` or another placeholder.

## Selection rules

- Derive variables from `policy.md`, using the legacy `initial_state`, inputs, and outputs only as discovery aids.
- Include a variable when the policy defines a fact or value that nodes must reuse across execution.
- Give each variable one canonical identifier, a precise definition including units when relevant, and one scope.
- Use `Execution` scope for one value shared by the execution.
- Use `Document ID`, `Subject ID`, or another explicit indexing scope when the value repeats.
- Deduplicate aliases by meaning and scope.

## Exclusions

- Do not create variables for legacy accumulators such as `results_after_*`.
- Do not create variables for node outcomes, pass/fail status, evidence, retries, errors, tool calls, approvals, or routing.
- Do not create predefined variables for source document handles, file paths, upload records, or document IDs supplied by the executor.
- Do not create predefined variables for matched templates or other presentation resources. Those are runtime resources, not policy values.
- Do not create predefined variables for document language, document type, page counts, blank-page lists, page IDs, source labels, or aliases. Keep such execution metadata in node history or agent working memory when needed.
- Do not copy policy-reference values such as annual caps into memory when they should be resolved through approved knowledge.
- Do not predefine temporary calculations that are not reused by another node.
- Do not invent a variable when the policy does not establish its meaning.

## Validation

- Every variable name must be unique.
- Every node-required reusable fact must have a predefined variable or an explicit review note explaining why agent working memory is sufficient.
- Runtime values are never written during adaptation.
- The output must be Markdown and must not be represented inside the JSON adaptation plan.
