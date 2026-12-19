# Policy Workflow Memory

## Purpose

`memory.json` is the shared working memory for one execution of a policy graph. Every node and hook agent in that execution reads the same document and records changes through the structured result it returns.

`memory.json` is the source of truth. `memory.md` beside it is a rendered view for human review: the executor rewrites it in full on every change and never reads it back. Nothing recovers structure from the Markdown, because its separators — blank lines and `#` — are also legal content, and that ambiguity silently dropped and truncated variables.

Node history remains a separate executor-owned artifact. Semantic results, attempts, routing, tool calls, errors, and approvals belong in node history rather than in memory.

## Runtime location

Each execution receives its own document and view:

```text
runtime/
└── <policy_id>/
    └── <execution_id>/
        ├── memory.json
        └── memory.md
```

Memory is not shared across executions. Cross-run or long-term subject memory is outside this contract.

The two files are not replaced atomically together, so a crash between the two writes can leave the view one change behind. Treat the view as a rendering and read `memory.json` for data.

## Document structure

The stored document is JSON validated against the `MemoryDocument` schema: `metadata`, `predefined_variables`, `working_variables`, and free-form `notes`. The rendered view presents the same content as:

```markdown
# Runtime Memory

## Metadata

- Memory format: 1.0.0
- Execution ID: <execution_id>
- Graph ID: <graph_id>

## Predefined variables

### `<canonical_variable_name>`

Definition: <meaning and unit>

Scope: <the concrete document or subject the value is keyed by>

Scope kind: <Execution, Document, or Subject>

Type: <dict, list, str, int, float, or bool>

Note: <optional observation recorded during execution>

Value:

<value>

## Agent working memory
```

The template may contain any number of predefined-variable sections. `Agent working memory` may begin empty. `Note` is omitted when no observation has been recorded.

## Metadata

Metadata identifies the memory file and is initialized by the executor:

| Field | Meaning |
| --- | --- |
| `Memory format` | Version of this memory document convention |
| `Execution ID` | Execution directory and runtime identity |
| `Graph ID` | Policy graph being executed |

The agent must not change metadata.

## Predefined variables

The policy-to-graph generation process derives predefined variables from the policy before execution, and a human reviewer approves the resulting template. Each variable has:

- one canonical heading;
- one definition;
- one scope and scope kind;
- one type;
- one optional `Note`; and
- one `Value` or `Values` area.

The heading is the variable name. The definition states its meaning and unit when relevant. The scope kind states the indexing dimension as one of `Execution`, `Document`, or `Subject`. The scope names the concrete document or subject the value is keyed by, such as `The paystub under review` or `paystub.pdf`; it must not restate the dimension, because `Scope: Document ID` says nothing that the scope kind does not already say.

After execution begins, an agent must not rename or delete a predefined variable or change its definition, scope, scope kind, or type. The agent may edit only its `Value` or `Values` area and its `Note`.

The type is one of `dict`, `list`, `str`, `int`, `float`, or `bool`, and states the shape of the value. A value that does not match its type is rejected; a `float` variable also accepts a whole number, and `bool` is never accepted as a number. A variable with no value yet holds `null`, which fits every type. The type also decides how a write is applied: a `dict` variable takes only the fields the writer gives and keeps its other fields (a given field is overwritten as a whole, and a field cannot be removed), while every other type is replaced whole. This holds for predefined and working variables alike. In an update, a `null` value changes nothing for any type, so a value cannot be cleared back to unset; to clear a note, write an empty note. When one result carries several rejected variable changes, the executor reports all of them at once and applies none.

Example scalar:

```markdown
### `execution_date`

Definition: Date used for policy evaluation.

Scope: The 2026-07-28 policy evaluation run

Scope kind: Execution

Type: str

Value:

2026-07-28
```

Example document-indexed variable, with an observation recorded against it:

```markdown
### `year_to_date_ei`

Definition: Year-to-date employee EI deduction in CAD.

Scope: The paystub under review

Scope kind: Document

Type: dict

Note: Labelled "Employment Insurance - EI" in the Employee Taxes table.

Values:

- `document_17`: 1123.45
- `document_18`: 980.30
```

Example subject-indexed variable:

```markdown
### `risk_score`

Definition: Current policy risk score.

Scope: The subject under assessment

Scope kind: Subject

Type: dict

Values:

- `subject_01`: 0.72
- `subject_02`: 0.31
```

A repeated value is keyed only by the identifier of its scope kind. A `Document`-scoped variable is not additionally nested under a subject, and a `Subject`-scoped variable is not additionally nested under an execution.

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

Scope: The paystub under review

Scope kind: Document

Type: dict

Values:

- `document_17`: 74.45
```

Before creating a variable, the agent must search the definitions and scopes of all existing variables to avoid near-duplicates. Variables created in working memory remain local to the current execution and do not automatically become part of the approved template.

## Where each kind of content belongs

Memory holds three different kinds of content, and they are not interchangeable:

| Content | Location | Write semantics |
| --- | --- | --- |
| A value a later node has to read back | That variable's `Value` or `Values` | Replace; a `dict` is merged field by field; `null` leaves it unchanged |
| An observation about one variable: how the document labelled it, why it is absent, which reading was chosen | That variable's `Note` | Replace; an empty note clears it, and `null` leaves it unchanged |
| Run-level context belonging to no single variable | Free-form prose | Append |

A `Note` is an execution-time observation, so unlike a `definition` it is not owned by the graph and may be rewritten as work proceeds. Free-form prose is appended instead of replaced, so no writer can erase what another recorded.

Prose never substitutes for a variable. Prose is not addressable: a later node cannot ask for one field of it, so it must re-read the source to get the value. In one measured run a 2,876-character prose dump of a paystub did not prevent later nodes from reopening the PDF — `cpp_qpp` still called `read_request_document` four times. If a later node needs the value, it belongs in a variable, however many variables that takes.

Prose is therefore for context that is genuinely not a value: what was attempted, what was ambiguous, what a reviewer should know. No content is required when variables are sufficient.

## Ownership

| Content | Owner | Agent behavior |
| --- | --- | --- |
| Metadata | Executor | Read only |
| Predefined variable names, definitions, scopes, scope kinds, and types | Policy-to-graph generator and human reviewer | Read only |
| Predefined variable values | Node and hook agents | Read, and write through the structured result |
| Variable notes | Node and hook agents | Read, and replace through the structured result |
| Structured variables created in working memory | Node and hook agents | Read, and write through the structured result |
| Free-form working-memory prose | Node and hook agents | Read, and append through the structured result |
| Node history | Executor, in a separate file | Not written through memory |

These are enforced boundaries rather than instruction-level ones. Every write is a validated delta against the fixed variable schema, so an agent cannot add, rename, or remove a predefined variable, and cannot replace or delete the document. A value and a note are replaced; prose is appended, so no writer can discard what another recorded. Prefer a structured variable whenever a later node needs to read the value back; a note is for an observation about one variable, and prose is for run-level context that is not a value.

## Structured updates and retries

Neither node nor hook agents edit memory directly. Each returns the changes
it wants on the `memory` field of the structured result it already produces, and
the executor validates them against the fixed variable schema and persists them
under the file lock. Delivering updates this way keeps a memory change free: a
dedicated memory tool would cost a full extra model round trip per node.

Updates are deltas, never replacements. A hook used to return a complete
replacement document, which silently deleted every predefined variable it did
not render, leaving later nodes with no slot to write to; a delta cannot express
that. Prose is appended rather than replaced for the same reason.

A rejected update fails the attempt as `invalid_output` rather than writing a
partial change. Changes persisted before a failed attempt remain in the document. A
retry receives the current memory and may correct or extend it. Each attempt is
recorded separately in node history, including the delta it applied.

## Deep Agents usage

The executor initializes `runtime/<policy_id>/<execution_id>/memory.json` from the approved generated template, validating it on the way in so a malformed package fails at initialization rather than at the first node that reads memory. It renders `memory.md` beside it and injects the current document as JSON into each node agent's prompt, read once at the start of that node attempt.

Every node agent receives:

- the same per-run memory document;
- its graph prompt and result requirement;
- approved policy and knowledge references;
- selected skills; and
- authorized tools.

The node agent reads definitions and scopes before assigning values, creates a complete structured variable in working memory only when no existing variable matches, uses free-form working memory only when needed, and returns any memory change together with its semantic result.

## Review rules

Because the memory is not parsed, review is semantic rather than structural. Review should confirm:

1. Metadata still identifies the intended execution and graph.
2. Predefined variable names, definitions, scopes, scope kinds, and types remain intact.
3. Every structured variable created in working memory has a canonical name, definition, scope kind, type, and value area.
4. Recorded values match their definitions and scopes.
5. Near-duplicate variables were not created.
6. Ambiguous information was not silently assigned.
7. Notes carry observations about their variable, not values a later node must read.
8. Values a later node reads were recorded as variables rather than left in prose.
9. Node-history records were not copied into memory as a second audit log.

The reference template is [`memory.template.md`](memory.template.md). A filled illustration is [`memory.example.md`](memory.example.md).
