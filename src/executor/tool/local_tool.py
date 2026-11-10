"""Load overlay `local_tools` references: `BaseTool` instances in package Python files.

Callers join the relative path with the relevant root before calling
`load_local_tools()`; it executes each source file once however many of its
symbols are referenced.
"""

import importlib.util
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

from langchain_core.tools import BaseTool

from executor.tool.tool_utils import ToolLoadError


def load_local_tools(references: Sequence[str]) -> list[BaseTool]:
    """Load `<path>.py:<symbol>` references in order, executing each file once."""

    modules: dict[Path, ModuleType] = {}
    tools: list[BaseTool] = []
    for reference in references:
        path_text, _, name = reference.rpartition(":")
        path = Path(path_text)
        if path not in modules:
            modules[path] = _exec_module(path)
        candidate = getattr(modules[path], name, None)
        if not isinstance(candidate, BaseTool):
            raise ToolLoadError(
                f"Tool reference must name a BaseTool instance: {path}:{name}"
            )
        tools.append(candidate)
    return tools


def _exec_module(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"_executor_tool_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ToolLoadError(f"Cannot load tool module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
