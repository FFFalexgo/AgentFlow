"""Case-scoped tool definitions, conversion, execution, and recording.

Benchmarks supply bound EvaluatorTool callables. Conversion exposes their schemas to LangChain; optional ToolSession execution keeps role-specific calls and results in one transcript. Domain state, synchronization, prompts, and scoring remain with the benchmark.
"""

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from datetime import date
from functools import wraps
from threading import RLock
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool, ToolException
from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError, model_validator


@dataclass(frozen=True, slots=True)
class EvaluatorTool:
    """One case-scoped callable exposed to the agent under test.

    `func` is the authoritative native implementation (or a wrapper that records
    the native trajectory around it). `args_schema` is the native tool schema
    when available; without it the schema is inferred from `func`.
    """

    name: str
    description: str
    func: Callable[..., Any]
    args_schema: type[BaseModel] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("EvaluatorTool.name must be non-empty.")
        if not callable(self.func):
            raise ValueError("EvaluatorTool.func must be callable.")


def index_tools(tools: Iterable[EvaluatorTool]) -> dict[str, EvaluatorTool]:
    """Index bound tools by name, preserving order and rejecting duplicates.

    The returned dictionary belongs to its caller and retains the original tool objects. It does not import functions, copy case state, execute calls, or record results. Build a separate index for each case and role; the same name may exist in different indices.
    """
    result: dict[str, EvaluatorTool] = {}
    for tool in tools:
        if not isinstance(tool, EvaluatorTool):
            raise TypeError("Case tools must be EvaluatorTool values.")
        if tool.name in result:
            raise ValueError(f"Duplicate case-scoped tool name: {tool.name!r}")
        result[tool.name] = tool
    return result


def build_base_tool(tool: EvaluatorTool) -> BaseTool:
    """Convert one `EvaluatorTool` into a LangChain `BaseTool`."""

    return StructuredTool.from_function(
        func=tool.func,
        name=tool.name,
        description=tool.description,
        args_schema=tool.args_schema,
    )


def build_base_tools(tools: Iterable[EvaluatorTool]) -> list[BaseTool]:
    """Convert case-scoped tools, rejecting duplicate names."""

    return [build_base_tool(tool) for tool in index_tools(tools).values()]


def serialize_tool_result(value: object) -> str:
    """Freeze JSON/text results, including nested Pydantic models and dates; reject unsupported values."""
    def normalize(item: object) -> object:
        if isinstance(item, BaseModel):
            return item.model_dump(mode="json")
        if isinstance(item, date):
            return item.isoformat()
        if isinstance(item, dict):
            return {key: normalize(child) for key, child in item.items()}
        if isinstance(item, list):
            return [normalize(child) for child in item]
        return item

    value = TypeAdapter(JsonValue).validate_python(normalize(value), strict=True)
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False)


class ToolCallRecord(BaseModel):
    """One call identified within its caller's role; arguments must be JSON values."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    arguments: dict[str, JsonValue]
    requestor: str = Field(min_length=1)


class TrajectoryMessage(BaseModel):
    """Delivered text, a grouped tool-call turn, or one matching tool result.

    Role names belong to the caller; only 'tool' is reserved for results. Frozen fields do not make nested argument dictionaries immutable. ToolSession copies incoming records before retaining them.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    role: str = Field(min_length=1)
    content: str | None = None
    tool_calls: tuple[ToolCallRecord, ...] = ()
    id: str | None = None
    requestor: str | None = None
    error: bool = False

    @model_validator(mode="after")
    def check_role(self) -> "TrajectoryMessage":
        """Keep result fields separate and require call ownership to match the turn."""
        if self.role == "tool":
            if not self.id or not self.requestor or self.tool_calls or self.content is None:
                raise ValueError("Tool results require content and call identity.")
        elif self.id is not None or self.requestor is not None or self.error:
            raise ValueError("Result fields require the tool role.")
        elif any(call.requestor != self.role for call in self.tool_calls):
            raise ValueError("Tool call requestor must match message role.")
        return self


def validate_trajectory(messages: tuple[TrajectoryMessage, ...]) -> None:
    """Require unique call IDs and exactly one correctly paired result per call."""
    calls = {}
    pending = set()
    for message in messages:
        for call in message.tool_calls:
            key = (call.requestor, call.id)
            if key in calls:
                raise ValueError("Duplicate tool call ID.")
            calls[key] = call
            pending.add(key)
        if message.role == "tool":
            key = (message.requestor, message.id)
            if key not in pending:
                raise ValueError("Unpaired tool result.")
            pending.remove(key)
    if pending:
        raise ValueError("Missing tool results.")


class ToolSession:
    """Own role-specific tools and one live transcript for an isolated case.

    Calls are serial under lock, including before_turn and result recording. A benchmark can hold this same reentrant lock around a complete interaction. ToolException and argument-validation failures become recoverable error results; other failures record a type-only execution_error and propagate. Native functions must translate their own expected errors to ToolException and perform any domain synchronization themselves.
    """

    def __init__(
        self, tools: Mapping[str, Sequence[EvaluatorTool]], *,
        before_turn: Callable[[], None] | None = None,
    ) -> None:
        """Index case-bound tools and optionally check benchmark availability before each turn."""
        if any(not role.strip() or role == "tool" for role in tools):
            raise ValueError("Tool owners require nonempty roles other than 'tool'.")
        self.tools = {role: index_tools(values) for role, values in tools.items()}
        self.trajectory: list[TrajectoryMessage] = []
        self.execution_error: str | None = None
        self.closed = False
        self.lock = RLock()
        self._before_turn = before_turn
        self._call_count = 0

    def wrap_tool(self, role: str, name: str) -> EvaluatorTool:
        """Expose one recorded callable, preserving its schema and allocating its call IDs."""
        tool = self.tools[role][name]

        @wraps(tool.func)
        def execute(**arguments: JsonValue) -> str:
            with self.lock:
                previous = {call.id for turn in self.trajectory for call in turn.tool_calls if call.requestor == role}
                self._call_count += 1
                while f"{role}_{self._call_count}" in previous:
                    self._call_count += 1
                call = ToolCallRecord(
                    id=f"{role}_{self._call_count}", name=name,
                    arguments=arguments, requestor=role,
                )
                results = self.process_turn(TrajectoryMessage(role=role, tool_calls=(call,)))
                return results[0].content

        return EvaluatorTool(name=tool.name, description=tool.description, func=execute, args_schema=tool.args_schema)

    def process_turn(self, message: TrajectoryMessage) -> tuple[TrajectoryMessage, ...]:
        """Record delivered text or execute a role's calls once, returning paired text results.

        Reject closed sessions, direct result submissions, and duplicate IDs before recording or execution. Preserve caller IDs and grouping. Unexpected failures retain preceding mutations and a sanitized failed result; later calls in that batch are not executed. No retry, rollback, or state reconstruction occurs. Availability-check failures propagate before the turn is recorded.
        """
        with self.lock:
            if self.closed:
                raise ValueError("Tool session is closed.")
            if self._before_turn is not None:
                self._before_turn()
            if message.role == "tool":
                raise ValueError("Tool results are produced by the session.")
            ids = [call.id for call in message.tool_calls]
            previous = {call.id for turn in self.trajectory for call in turn.tool_calls if call.requestor == message.role}
            if len(ids) != len(set(ids)) or any(id in previous for id in ids):
                raise ValueError("Tool calls require unique nonempty IDs within each role.")
            self.trajectory.append(message.model_copy(deep=True))
            results = []
            for call in message.tool_calls:
                try:
                    failed = False
                    try:
                        tool = self.tools.get(message.role, {}).get(call.name)
                        if tool is None:
                            raise ToolException("Tool is unavailable to this role.")
                        schema = tool.args_schema or build_base_tool(tool).args_schema
                        try:
                            arguments = schema.model_validate(deepcopy(call.arguments)).model_dump()
                        except ValidationError as error:
                            raise ToolException(str(error)) from error
                        result = tool.func(**arguments)
                    except ToolException as error:
                        result, failed = "Error: " + str(error), True
                    content = serialize_tool_result(result)
                except Exception as error:
                    self.execution_error = type(error).__name__
                    self.trajectory.append(TrajectoryMessage(
                        role="tool", id=call.id, requestor=call.requestor,
                        content="Tool execution failed.", error=True,
                    ))
                    raise
                record = TrajectoryMessage(role="tool", id=call.id, requestor=call.requestor, content=content, error=failed)
                self.trajectory.append(record)
                results.append(record)
            return tuple(results)

    def close(self) -> None:
        """Disable execution and release tool references while retaining the transcript."""
        with self.lock:
            self.closed = True
            self.tools.clear()
