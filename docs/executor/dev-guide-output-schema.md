# Dev Guide: Per-Node `output_schema`

Log of the functional change adding overlay-driven structured output per node.

## What was added

Overlay nodes may now declare an optional `output_schema` (a JSON Schema object).
When present, the executor builds a per-node Pydantic result model from it and
forces the node agent to return a `structured_result` matching that schema. It
does not replace the graph `result_requirement` or Decide `outcome` routing; it
only constrains the extra structured payload.

## Core logic

- `build_node_result_model(node_id, output_schema)` — creates a `NodeResult`
  subclass whose `structured_result` field is typed to the schema.
- `json_schema_to_pydantic_type()` — recursively maps JSON Schema fragments
  (objects, arrays, scalars, enums, `type` unions with `null`, and local `#/`
  `$ref`s) to Python/Pydantic types. Property `description` is carried into
  fields; `additionalProperties: false` maps to Pydantic `extra="forbid"`.
- `NodeExecutionSpec` resolves the overlay schema at build time and stores both
  `output_schema` and the derived `result_model` (falls back to base
  `NodeResult` when absent; raises `NodeExecutionSpecError` on invalid schema).
- The schema is injected into the node prompt so the agent sees the required
  shape, and the agent's structured-output tool is bound to `result_model`.
- Result validation and serialization use the per-node model
  (`model_validate` / `model_dump`).

## Main files

- [src/executor/node/node.py](../../src/executor/node/node.py) — model builder, schema→type
  mapping, spec wiring.
- [src/executor/graph.py](../../src/executor/graph.py) — `output_schema(node_id)`
  overlay accessor.
- [src/executor/prompt/prompt.py](../../src/executor/prompt/prompt.py) — injects the schema
  section into the node instruction.
- [src/executor/node/node_executor.py](../../src/executor/node/node_executor.py) —
  binds `ToolStrategy(node.result_model)` and passes the schema to the prompt.
- [src/executor/runtime.py](../../src/executor/runtime.py) — validates and dumps
  with the per-node model.
- [schema/overlay.schema.json](../../schema/overlay.schema.json) — overlay bumped
  to `2.1.0`; adds `output_schema`. See also OVERLAY_SCHEMA.md and the example.

## Representing "no value": `not_applicable`

Do not use JSON `null` in an `output_schema` to mean "does not apply". Some
models (Nova, Luna) write the string `"null"` or omit the field, and neither
hint text nor field descriptions fixed this. Use the explicit string
`not_applicable` instead, so the choice appears in the tool-facing schema.

- A field that is already an enum: add `"not_applicable"` to the `enum`
  (`risk_severity` in `sop_bench`).
- A free-form field: define the value once in the node's `$defs` and reference it
  from `anyOf`:

  ```json
  "$defs": {"NotApplicable": {"type": "string", "enum": ["not_applicable"]}},
  "properties": {
    "last_violation_date": {
      "anyOf": [
        {"$ref": "#/$defs/NotApplicable"},
        {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$"}
      ]
    }
  }
  ```

  The converter resolves only local `#/` references, so each node schema carries
  its own `NotApplicable` definition; the name is a convention, not a shared type.
- Tie it to the field that decides applicability with `if`/`then`/`else`
  (`previous_violations_count == 0` requires `not_applicable`, otherwise a date;
  `delivery_method == "mail"` requires `confirmed_email = not_applicable`). This
  rejects both the string `"null"` and a wrong `not_applicable`.
- `if`/`then`/`else`, `not`, `const`, and `pattern` are enforced only at
  validation; the tool-facing schema shows just the `not_applicable` option
  (`const`) next to the other branch. State the rule in the field description,
  `result_requirement`, or `guidance` too, using the same word.
- Keep dependent text in step: memory variable definitions and prompts say
  `not_applicable`, and the overlay `graph_hash` is refreshed after `graph.json`
  changes (`canonical_graph_hash`).
- Hooks need no null special case. `PersistDisputeResults` and
  `PersistReferralResults` skip only values that are `None` because the model
  omitted an optional field.

Observed on 2026-11-16 (Nova and Luna, `smart_dispute` and `sop_bench`): the
string `"null"` went from about 76 to 176 occurrences per run to zero, and Luna's
`sop_bench` rejected submissions went from about 1900 to zero. Nova's `sop_bench`
input tokens rose about 4%. Haiku and Sonnet were not rerun; they already wrote
JSON `null`.
