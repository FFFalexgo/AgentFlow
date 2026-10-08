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
- `_python_type_for` / `_object_model` / `_resolve_ref` — recursively map JSON
  Schema fragments (objects, arrays, scalars, enums, `type` unions with `null`,
  and local `#/` `$ref`s) to Python/Pydantic types. Property `description` is
  carried into fields; `additionalProperties: false` maps to Pydantic
  `extra="forbid"`.
- `NodeExecutionSpec` resolves the overlay schema at build time and stores both
  `output_schema` and the derived `result_model` (falls back to base
  `NodeResult` when absent; raises `NodeExecutionSpecError` on invalid schema).
- The schema is injected into the node prompt so the agent sees the required
  shape, and the agent's structured-output tool is bound to `result_model`.
- Result validation and serialization use the per-node model
  (`model_validate` / `model_dump`).

## Main files

- [src/executor/node.py](../../src/executor/node.py) — model builder, schema→type
  mapping, spec wiring.
- [src/executor/graph.py](../../src/executor/graph.py) — `output_schema(node_id)`
  overlay accessor.
- [src/executor/prompt.py](../../src/executor/prompt.py) — injects the schema
  section into the node instruction.
- [src/executor/node_executor.py](../../src/executor/node_executor.py) —
  binds `ToolStrategy(node.result_model)` and passes the schema to the prompt.
- [src/executor/runtime.py](../../src/executor/runtime.py) — validates and dumps
  with the per-node model.
- [schema/overlay.schema.json](../../schema/overlay.schema.json) — overlay bumped
  to `2.1.0`; adds `output_schema`. See also OVERLAY_SCHEMA.md and the example.
