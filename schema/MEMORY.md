# Policy Workflow Memory

## Purpose

`memory.md` is the shared working memory for one execution of a policy graph. Every node agent in that execution reads and writes the same file through the Deep Agents memory backend.

The memory is ordinary Markdown. It has no YAML front matter, JSON representation, or machine parser.

Node history remains a separate executor-owned artifact. Semantic results, attempts, routing, tool calls, errors, and approvals belong in node history rather than `memory.md`.

## Runtime location

Each execution receives its own file:

```text
runtime/
└── <policy_id>/
    └── <execution_id>/
        └── memory.md
```

Memory is not shared across executions. Cross-run or long-term subject memory is outside this contract.

## Document structure

```markdown
# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: <execution_id>
- Graph ID: <graph_id>

## Predefined variables

### `<canonical_variable_name>`

Definition: <meaning and unit>

Scope: <execution, subject ID, document ID, or another named indexing scope>

Value:

<value>

## Agent working memory
```

The template may contain any number of predefined-variable sections. `Agent working memory` may begin empty.

## Metadata

Metadata identifies the memory file and is initialized by the executor:

| Field | Meaning |
| --- | --- |
| `Memory format` | Version of this Markdown convention |
| `Execution ID` | Execution directory and runtime identity |
| `Graph ID` | Policy graph being executed |

The agent must not change metadata.

## Predefined variables

The policy-to-graph generation process derives predefined variables from the policy before execution, and a human reviewer approves the resulting template. Each variable has:

- one canonical heading;
- one definition;
- one scope; and
- one `Value` or `Values` area.

The heading is the variable name. The definition states its meaning and unit when relevant. The scope states whether the value applies to the execution or repeats by an identifier such as subject ID or document ID.

After execution begins, an agent must not rename or delete a predefined variable or change its definition or scope. The agent may edit only its `Value` or `Values` area.

Example scalar:

```markdown
### `execution_date`

Definition: Date used for policy evaluation.

Scope: Execution

Value:

2026-07-28
```

Example document-indexed variable:

```markdown
### `year_to_date_ei`

Definition: Year-to-date employee EI deduction in CAD.

Scope: Document ID

Values:

- `document_17`: 1123.45
- `document_18`: 980.30
```

Example subject-indexed variable:

```markdown
### `risk_score`

Definition: Current policy risk score.

Scope: Subject ID

Values:

- `subject_01`: 0.72
- `subject_02`: 0.31
```

A repeated value is keyed only by the identifier named in its scope. A document-scoped variable is not additionally nested under a subject, and a subject-scoped variable is not additionally nested under an execution.

Only the value is stored in the value area. Units and interpretation remain in the definition. Evidence belongs in the semantic result recorded by node history.

## Semantic variable matching

Agents match requested information to existing predefined variables and structured variables in working memory by meaning and stated scope, not by name similarity alone.

The canonical heading is the only name used when writing a matched value. An agent must not create `ei_value`, for example, when the definition and scope of `year_to_date_ei` already match the requested information.

When several definitions plausibly match, the agent must use the node instructions and available context to resolve the meaning. If the ambiguity remains material, the agent must not assign a value silently; it should report the uncertainty through its semantic result or approved human-input mechanism.

## Agent working memory

When reusable information does not match any existing variable, the agent may create a structured variable under `Agent working memory`. It must use the same structure as a predefined variable:

```markdown
### `ei_cap_variance`

Definition: Difference between the year-to-date employee EI deduction and the applicable cap in CAD.

Scope: Document ID

Values:

- `document_17`: 74.45
```

Before creating a variable, the agent must search the definitions and scopes of all existing variables to avoid near-duplicates. Variables created in working memory remain local to the current execution and do not automatically become part of the approved template.

Information that is useful but does not need a reusable variable may be written under `Agent working memory`.

The working-memory section is free-form. Agents may add headings, prose, lists, tables, or calculations when useful. No content is required when variables are sufficient.

## Ownership

| Content | Owner | Agent behavior |
| --- | --- | --- |
| Metadata | Executor | Read only |
| Predefined variable names, definitions, and scopes | Policy-to-graph generator and human reviewer | Read only |
| Predefined variable values | Node and hook agents | Read, and write through the structured result |
| Structured variables created in working memory | Node and hook agents | Read, and write through the structured result |
| Free-form working-memory prose | Node and hook agents | Read, and append through the structured result |
| Node history | Executor, in a separate file | Not written through memory |

These are enforced boundaries rather than instruction-level ones. Every write is a validated delta against the fixed variable schema, so an agent cannot add, rename, or remove a predefined variable, and cannot replace or delete the document. Prose is appended rather than replaced, so no writer can discard what another recorded. Prefer a structured variable whenever a later node needs to read the value back; prose is for context that is not a reusable value.

## Structured updates and retries

Neither node nor hook agents edit `memory.md` directly. Each returns the changes
it wants on the `memory` field of the structured result it already produces, and
the executor validates them against the fixed variable schema and persists them
under the file lock. Delivering updates this way keeps a memory change free: a
dedicated memory tool would cost a full extra model round trip per node.

Updates are deltas, never replacements. A hook used to return a complete
replacement document, which silently deleted every predefined variable it did
not render, leaving later nodes with no slot to write to; a delta cannot express
that.

A rejected update fails the attempt as `invalid_output` rather than writing a
partial change. Changes persisted before a failed attempt remain in the file. A
retry receives the current memory and may correct or extend it. Each attempt is
recorded separately in node history, including the delta it applied.

## Deep Agents usage

The executor initializes `runtime/<policy_id>/<execution_id>/memory.md` from the approved generated template and injects the current document into each node agent's prompt, read once at the start of that node attempt.

Every node agent receives:

- the same per-run memory file;
- its graph prompt and result requirement;
- approved policy and knowledge references;
- selected skills; and
- authorized tools.

The node agent reads definitions and scopes before assigning values, creates a complete structured variable in working memory only when no existing variable matches, uses free-form working memory only when needed, and returns any memory change together with its semantic result.

## Review rules

Because the memory is not parsed, review is semantic rather than structural. Review should confirm:

1. Metadata still identifies the intended execution and graph.
2. Predefined variable names, definitions, and scopes remain intact.
3. Every structured variable created in working memory has a canonical name, definition, scope, and value area.
4. Recorded values match their definitions and scopes.
5. Near-duplicate variables were not created.
6. Ambiguous information was not silently assigned.
7. Node-history records were not copied into memory as a second audit log.

The reference template is [`memory.template.md`](memory.template.md). A filled illustration is [`memory.example.md`](memory.example.md).
