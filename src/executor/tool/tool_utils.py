"""Failure handling shared by local and MCP tools.

Build tools with `robust_tool`, which raises `ToolRecoverableException` back
to the model as a normal `ERROR: ...` result instead of failing the whole node
attempt, and optionally enforces an output schema;
`enable_recoverable_arguments()` extends the same treatment to malformed
arguments. Loaders live in `local_tool` and `mcp_tool`.
"""

import functools
import json
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ValidationError


class ToolLoadError(ValueError):
    """Raised when an overlay tool reference cannot be loaded."""


@dataclass(frozen=True, slots=True)
class ToolConfig:
    """One overlay `local_tools` / `mcp_tools` entry; `None` means unlimited.

    `max_call_cnt` caps calls per node attempt and is enforced by
    `ToolControlMiddleware`.
    """

    tool_reference: str
    max_call_cnt: int | None = None


_TOOL_CONFIG_KEY = "tool_config"


def attach_tool_config(tool_instance: BaseTool, config: ToolConfig) -> BaseTool:
    """Return a copy of the tool carrying its overlay config in `metadata`.

    Copies because a package tool module may re-export one shared `BaseTool`
    instance to several nodes, each with its own config.
    """

    metadata = {**(tool_instance.metadata or {}), _TOOL_CONFIG_KEY: asdict(config)}
    return tool_instance.model_copy(update={"metadata": metadata})


def tool_config_of(tool_instance: BaseTool) -> ToolConfig | None:
    """Return the config attached by `attach_tool_config`, or None."""

    raw = (tool_instance.metadata or {}).get(_TOOL_CONFIG_KEY)
    return ToolConfig(**raw) if raw else None


class ToolRecoverableException(ValueError):
    """Indicates a recoverable error during request processing."""

class ToolNonRecoverableException(ValueError):
    """Indicates a non-recoverable error during request processing."""


def _tool_error_boundary(func: Callable[..., Any]) -> Callable[..., Any]:
    """Let tool logic raise `ToolRecoverableException`; return it as tool output.

    A tool that raises instead crashes the whole node attempt (the exception
    propagates out of agent.invoke()); returning the message as a string lets
    the model see it as a normal tool result and self-correct within the same
    attempt. Folded into `robust_tool`, which applies it under `@tool(...)` so
    the decorated callable is what LangChain invokes; not meant to be applied
    on its own.
    """

    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return func(*args, **kwargs)
        except ToolRecoverableException as error:
            return f"ERROR: {error}"

    return wrapper


def with_output_schema(model: type[BaseModel]) -> Callable[[BaseTool], BaseTool]:
    """Advertise a tool's output JSON schema and enforce it on every result.

    No provider tool-call protocol carries an output schema, and
    `parse_docstring=True` drops the docstring's `Returns:` section, so a tool
    that returns structured JSON has to state its output shape in the
    description. Deriving that text from the Pydantic output model keeps the
    field names and descriptions in one place instead of restating them in
    prose that can drift.

    The description is only a claim, so the wrapped callable's return value is
    validated against `model` and normalized with `model_dump(mode="json")`.
    Without that check a drifted return value still reaches the model:
    LangChain's `_stringify` falls back to `str()` when `json.dumps` fails, so
    a bare `BaseModel` arrives as a Pydantic repr that contradicts the
    advertised schema. A mismatch is a bug in the tool rather than something
    the model can fix by calling again, so it raises
    `ToolNonRecoverableException`.

    A `str` result passes through unvalidated: that is how `robust_tool`'s
    recoverable-error boundary reports a recoverable error, and the two
    behaviors have to compose. Apply this one above `@tool(...)`.
    """

    schema = json.dumps(model.model_json_schema(), ensure_ascii=False)

    def decorate(tool_instance: BaseTool) -> BaseTool:
        tool_instance.description = (
            f"{tool_instance.description}\n"
            f"Returns a JSON object matching this schema: {schema}"
        )
        func = getattr(tool_instance, "func", None)
        if not callable(func):
            raise ToolLoadError(
                "with_output_schema requires a tool with a sync func: "
                f"{tool_instance.name}"
            )

        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            result = func(*args, **kwargs)
            if isinstance(result, str):
                return result
            try:
                return model.model_validate(result).model_dump(mode="json")
            except ValidationError as error:
                raise ToolNonRecoverableException(
                    f"Tool {tool_instance.name!r} returned output that does "
                    f"not match {model.__name__}: {error}"
                ) from error

        tool_instance.func = wrapper
        return tool_instance

    return decorate


def robust_tool(
    name: str,
    *,
    output_model: type[BaseModel] | None = None,
    parse_docstring: bool = False,
    error_boundary: bool = True,
    args_schema: type[BaseModel] | None = None,
    description: str | None = None,
) -> Callable[[Callable[..., Any]], BaseTool]:
    """Build a `BaseTool` by composing `tool`, `_tool_error_boundary`, and
    `with_output_schema`.

    The standard way to build a policy-package or executor tool. `tool(name,
    parse_docstring=parse_docstring)` is what turns `func` into a `BaseTool`
    in the first place. 
    
    Before that, `func` is wrapped in `_tool_error_boundary`, so a raised
    `ToolRecoverableException` comes back to the model as a normal
    `ERROR: ...` result instead of failing the whole node attempt. Set 
    `error_boundary=False` only for a tool that already turns every
    domain-level failure into return-value data and should let a genuine 
    bug crash the attempt
    
    Passing `output_model` layers `with_output_schema` on top, advertising 
    the tool's output JSON schema and validating every result against it (a 
    tool that already returns a plain string omits it, see `with_output_schema`). 

    `args_schema` and `description` replace what `tool` would infer from the
    signature and docstring, for tools whose schema comes from elsewhere (MCP).
    """

    def decorate(func: Callable[..., Any]) -> BaseTool:
        bound = _tool_error_boundary(func) if error_boundary else func
        tool_instance = tool(
            name,
            parse_docstring=parse_docstring,
            args_schema=args_schema,
            description=description,
        )(bound)
        if output_model is not None and parse_docstring:
            tool_instance = with_output_schema(output_model)(tool_instance)
        return tool_instance

    return decorate


def enable_recoverable_arguments(tools: Iterable[BaseTool]) -> list[BaseTool]:
    """Return malformed tool arguments as a tool result, not a dead attempt.

    `BaseTool.handle_validation_error` defaults to `False`, so LangChain
    re-raises the `ValidationError` from checking arguments against the tool's
    schema and it propagates out of `agent.invoke()`, failing the whole node
    attempt. A malformed call is the case the model is most able to fix on its
    next turn, so it comes back as an `ERROR: ...` result like any other
    recoverable tool error. Mutates the given tools and returns them, so call
    it on the assembled list just before handing it to an agent builder.
    """

    collected = list(tools)
    for tool_instance in collected:
        # Same "ERROR: ..." convention as the error boundary in robust_tool.
        # Report malformed arguments with the same convention as tool errors.
        tool_instance.handle_validation_error = lambda error: f"ERROR: {error}"
    return collected
