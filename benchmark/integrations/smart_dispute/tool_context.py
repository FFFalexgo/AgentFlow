"""Bind policy-package tools to one prepared Smart Dispute case."""

from collections.abc import Callable
from contextvars import ContextVar, Token
from typing import Any

ToolInvoker = Callable[[str, dict[str, Any]], Any]

_ACTIVE_INVOKER: ContextVar[ToolInvoker | None] = ContextVar(
    "smart_dispute_active_tool_invoker",
    default=None,
)


def bind_case_tools(
    invoker: ToolInvoker,
) -> Token[ToolInvoker | None]:
    """Make one case's operation dispatcher available to package tools."""

    return _ACTIVE_INVOKER.set(invoker)


def reset_case_tools(
    token: Token[ToolInvoker | None],
) -> None:
    """Restore the previous case dispatcher."""

    _ACTIVE_INVOKER.reset(token)


def invoke_case_tool(name: str, **arguments: Any) -> Any:
    """Invoke one operation against the current isolated case."""

    invoker = _ACTIVE_INVOKER.get()
    if invoker is None:
        raise RuntimeError("Smart Dispute case tools are not bound.")
    return invoker(name, arguments)
