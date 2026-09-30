"""Load file-based overlay tool references.

Callers join the relative path with the relevant root before calling
`load_tool()`.
"""

import importlib.util
from pathlib import Path

from langchain_core.tools import BaseTool


class ToolLoadError(ValueError):
    """Raised when an overlay tool reference cannot be loaded."""


def load_tool(reference: str) -> BaseTool:
    """Load one overlay tool reference into a `BaseTool` instance."""

    path_text, _, symbol = reference.rpartition(":")
    path = Path(path_text)
    return _load_tool_from_file(path, symbol)


def _load_tool_from_file(path: Path, name: str) -> BaseTool:
    module_name = f"_executor_tool_{name}"
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ToolLoadError(f"Cannot load tool module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    candidate = getattr(module, name, None)
    if not isinstance(candidate, BaseTool):
        raise ToolLoadError(
            f"Tool reference must name a BaseTool instance: {path}:{name}"
        )
    return candidate
