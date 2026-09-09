"""Minimal case-scoped tool wrapper for the evaluator bridge.

This is intentionally thin. A benchmark integration wraps its native tools as
`EvaluatorTool` values; `build_base_tool` converts one into the LangChain
`BaseTool` the executor currently consumes. Keeping the conversion here isolates
the executor/LangChain coupling from the benchmark-facing contracts.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel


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
        if not self.name or not self.name.strip():
            raise ValueError("EvaluatorTool.name must be non-empty.")
        if not callable(self.func):
            raise ValueError("EvaluatorTool.func must be callable.")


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

    seen: set[str] = set()
    result: list[BaseTool] = []
    for tool in tools:
        if tool.name in seen:
            raise ValueError(f"Duplicate case-scoped tool name: {tool.name!r}")
        seen.add(tool.name)
        result.append(build_base_tool(tool))
    return result
