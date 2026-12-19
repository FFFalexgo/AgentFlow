# Dev Guide: Building Tools for Agent Nodes

Guidance for writing `@tool`-decorated functions that get handed to a node or
hook agent.

## The docstring is the only spec the model sees

Tool docstrings are rendered into the model's tool schema — they are prompt
text, not internal documentation. Write them the way you'd document a public
API to a caller who cannot read your source:

- One-line summary of what the tool does.
- A short "use this when/instead of..." rationale so the model knows when to
  reach for it.
- `Args:` — type, unit, and any edge case (empty list, missing value,
  rounding tolerance) the model needs to pass a valid call.
- `Returns:` — what shape and unit to expect back.

### Don't over-specify with a single example

A docstring that leans on one concrete example can anchor the model onto that
example in unrelated situations. Compare:

```python
# Too specific — biases the model toward one document layout
reported: The amount printed on the paystub to compare against. If it only
    prints separate category subtotals (e.g. Pre Tax Deductions, Employee
    Taxes, Post Tax Deductions instead of one "Total Deductions" line), sum
    those subtotals first and pass that sum as `reported`.

# General — same guidance, works for any figure/document shape
reported: The amount to compare against. If the source does not print a
    single combined figure for this value, derive it from the relevant
    printed subtotals before calling this tool.
```

This actually happened in this repo: the paystub `values_match` tool
originally said "the amount printed on the paystub," which pushed the model
to look for one literal printed field. When the document only had category
subtotals and no combined total, the model failed to find a match and
escalated the node to `needs_review` instead of summing the subtotals itself
as it did in earlier runs without the tool. Loosening the docstring to a
general instruction fixed it without hard-coding a specific document shape.

## Keep tools deterministic and single-purpose

Tools exist to remove arithmetic/parsing errors the model would otherwise
make by hand — not to make decisions on the model's behalf. `sum_line_items`
adds; `values_match` compares within tolerance. Neither one decides *which*
line items belong in the sum, or *what* the reported value should be — that
judgment stays with the model, guided by the node prompt and policy text.

## Declare `parse_docstring=True` so `Args:` reaches the schema

`@tool("name")` on its own does **not** split your `Args:` section into
per-parameter schema descriptions — it dumps the whole docstring, indentation
and all, into the tool description and leaves every parameter description
empty. `@tool("name", parse_docstring=True)` gives each parameter its own
`description` in `args_schema`, which is what the provider renders next to the
argument the model is filling in.

One caveat: the parser keeps the summary and the prose paragraphs but
**drops the `Returns:` section**. Declare the output with a Pydantic model
instead — see the next section.

```python
@robust_tool("values_match", parse_docstring=True)
def values_match(computed: float, reported: float, tolerance: float = 1.00) -> dict[str, Any]:
    """Compare a computed amount to a reported amount.

    Use this to decide whether a computed value matches a reported value,
    without being tripped up by floating-point rounding noise from
    intermediate arithmetic.

    Args:
        computed: The amount this node calculated from the source inputs.
        ...
    """
```

## Declare the output with a Pydantic model

No tool-call protocol carries an output schema: the tool definition sent to the
provider has only `name`, `description`, and `parameters` (the input schema),
and the Python return annotation never reaches the model. So a tool's output
shape has to be stated in the description — but generate that text from a
Pydantic model instead of writing it by hand, so field names and descriptions
live in one place and cannot drift.

The pattern: define an output model with per-field descriptions, return
`model_dump()`, and build the tool with `robust_tool`'s `output_model`
(`src/executor/tool/tool_utils.py`):

```python
from executor.tool import robust_tool


class SumLineItemsResult(BaseModel):
    """Exact sum of a list of paystub line-item amounts."""

    total: float = Field(
        description="Sum of every supplied amount; 0.0 when no amounts were given."
    )


@robust_tool("sum_line_items", output_model=SumLineItemsResult, parse_docstring=True)
def sum_line_items(values: list[float]) -> dict[str, Any]:
    """..."""

    return SumLineItemsResult(total=float(sum(values))).model_dump()
```

`robust_tool` builds the `BaseTool`, wraps it with a recoverable-error
boundary (see below), and — because `output_model` is set — validates every
result against it and appends its JSON schema to the description. The tool
result is then real JSON (`{"total": 3.3000000000000003}`), which the model
can parse and quote without reformatting.

The schema check also enforces what it advertises: a return value that does
not match `output_model` raises `ToolNonRecoverableException`, because a tool
whose output contradicts its own description is a bug in the tool, not
something the model can fix by calling again. This is what keeps the
description honest — without it, a drifted return value still reaches the
model, since LangChain's `_stringify` tries `json.dumps` and silently falls
back to `str()`, so a bare `BaseModel` would arrive as a Pydantic repr
(`matched=True difference=0.0 tolerance=1.0`).

Return `model_dump()` (or the model instance, which is normalized for you).

The cost of this pattern is the schema's tokens in every tool description, so
keep output models small and single-purpose.

## Errors: let the model self-correct instead of crashing the attempt

An uncaught exception from a tool call propagates out of the agent loop and
fails the whole node attempt. `robust_tool` always wraps the callable in a
recoverable-error boundary, so raising `ToolRecoverableException` for a bad
call the model could plausibly fix on retry (bad path, out-of-range offset,
unknown reference) comes back as a normal `ERROR: ...` tool result instead of
failing the attempt:

```python
from executor.tool import ToolRecoverableException, robust_tool


@robust_tool("read_page", parse_docstring=True)
def read_page(offset: int) -> str:
    """..."""
    if offset < 0:
        raise ToolRecoverableException("offset must be >= 0")
    ...
```

Both live in `src/executor/tool/tool_utils.py`; build every policy-package tool with
`robust_tool` rather than stacking `@tool(...)` and an error boundary by
hand.

Reserve an uncaught/non-recoverable exception for genuinely unrecoverable
conditions (e.g. a corrupted or oversized document) where retrying the same
tool call cannot help.

Malformed *arguments* are handled for you and need no per-tool code. LangChain
validates arguments against the tool's input schema and, with its default
`handle_validation_error=False`, re-raises the `ValidationError` out of
`agent.invoke()` — killing the attempt over a call the model could simply
reissue. The executor therefore runs every assembled tool list through
`enable_recoverable_arguments()` (`src/executor/tool/tool_utils.py`), which turns that
into the same `ERROR: ...` result. Both tool-list assembly points apply it:
`NodeExecutor._invoke_agent` and `NodeHook.invoke_deep_agent`, so a new agent entry
point must apply it too.

## Bound inputs and outputs explicitly

Validate ranges/sizes the model might get wrong (offsets, limits, byte caps)
and return an actionable message rather than silently truncating or
crashing. See `read_request_document_tool` for the pattern: it validates
`offset`/`limit` against fixed caps and raises a `RecoverableException` with
the valid range when they're out of bounds.

If a tool is called repeatedly against the same input (e.g. re-reading a
large document), consider a call-count cap that redirects the model to reuse
content it already has, rather than letting it loop indefinitely — see
`_document_read_capped`.

## Naming and typing

- Give every tool an explicit stable name via `@tool("name")` — this is what
  shows up in `tools_used` in node history/trajectories, independent of the
  Python function name.
- Use plain, JSON-schema-friendly parameter types (`float`, `str`,
  `list[float]`) so the tool schema serializes consistently across model
  providers.
- Return `model_dump()` of a Pydantic output model; never return a custom
  object. Under `with_output_schema` a returned model instance is normalized
  and a mismatched return value is rejected.

## Shared tools across fixture graphs

`fixtures/shared_tools/` holds tool implementations reused by more than one
fixture policy graph. A graph-level `package/tools/*.py` module imports the
shared implementation and re-exports it alongside that graph's local tools.
Overlays always reference the graph-level module, for example:

```json
"local_tools": [{"tool_reference": "tools/paystub_tools.py:values_match"}]
```

This keeps every overlay source inside its policy package while allowing the
implementation to be shared. The shared-tools package is not a registry and
overlays do not use bare shared-tool names. During graph loading,
`validate_tool_sources` checks the package path of each `local_tools` entry and
loads each referenced symbol to verify that it is a `BaseTool`.

To add a new shared tool, define it in a module under `fixtures/shared_tools/`
and import/re-export it from each graph-level tool module that needs it.

## Local tools and MCP tools

The runtime dependency group in `pyproject.toml` includes `mcp>=1.28,<2`; the loader and fixture servers use the MCP Python SDK v1 API.

An overlay node lists Python tools under `local_tools` and tools served by an
external MCP server under `mcp_tools`. They differ in who applies the shared
failure mechanisms:

| | `local_tools` | `mcp_tools` |
| --- | --- | --- |
| Reference | `tools/x.py:name` | `<server>:<tool>`, server defined in `config/mcp.toml` |
| Built by | the tool author, with `robust_tool` | `load_mcp_tools`, which applies `robust_tool` and, when the server declares an `outputSchema`, `with_output_schema` |
| Error boundary, output schema | the author's choice per tool | always on |
| Malformed arguments | `enable_recoverable_arguments` on the assembled list | same |
| Validated | at graph load (path, symbol is a `BaseTool`) | shape only at graph load; server and tool existence when the node runs |
| Recorded | source copied to `audit/` (paths under `sources.tools`); references under `sources.local_tools` in `file-manifest.json` | references under `sources.mcp_tools` in `file-manifest.json` |

MCP servers are separate, already-running processes reached over streamable
HTTP. Register each one under `[servers.<name>]` in `config/mcp.toml` with a
`url`; any number of servers may be listed. To try it locally, start the
fixture server before running `fixtures/dlmlfraud_124_paystub_test` (see
`run_executor_guide.md`).

### Optional parameters and `null`

The loader makes every optional parameter nullable in the schema the model
sees, and drops every `null` argument before calling the server. So `null`
means "use the default": omitting an optional parameter and sending `null` are
the same, and the server applies its own default. The server declares
`int = 3`, not `int | None = 3`, and the tool function never receives `null`
from the loader. One rule follows for the server:

- `null` must not carry a meaning of its own (for example "no limit" for a
  parameter whose default is `3`). When a special meaning is needed, model it
  as an enum value, e.g. `Literal["unlimited"]` or a `str` enum, so the model
  sends it explicitly.

The model only sees the tool's input schema, so say so in the parameter
description, e.g. `"Second number to add; null or omitted means 0."`.

## Checklist before adding a tool to a node

- [ ] Docstring explains *when* to use the tool, not just what it computes.
- [ ] Guidance in the docstring generalizes across the documents/inputs the
      node will see — no single-example anchoring.
- [ ] `parse_docstring=True` is set, and the output shape comes from a Pydantic
      model via `with_output_schema` rather than a `Returns:` section.
- [ ] Tool does one deterministic thing; judgment calls stay in the prompt.
- [ ] Recoverable errors return as tool output via `tool_error_boundary`; only
      truly fatal errors raise.
- [ ] Inputs (offsets, sizes, tolerances) are validated with clear bounds.
- [ ] If the tool is meant to be mandatory for a given node, the node prompt
      says so explicitly — the harness will not force it for you.
- [ ] MCP tools: `null` must not carry a meaning of its own (use an enum
      value instead), and the parameter description says what omitting does.
