"""Overlay `local_tools` loading from graph-local source files."""

from pathlib import Path

import pytest

from executor.tool.local_tool import load_local_tools
from executor.tool.tool_utils import ToolLoadError

TOOLS_MODULE = '''
from langchain_core.tools import tool


@tool("double")
def double(value: float) -> float:
    """Double a number."""

    return value * 2


NOT_A_TOOL = object()
'''


def write_tools_module(tmp_path: Path) -> Path:
    path = tmp_path / "tools.py"
    path.write_text(TOOLS_MODULE, encoding="utf-8")
    return path


def test_load_local_tool_resolves_file_based_tool(tmp_path: Path) -> None:
    path = write_tools_module(tmp_path)

    loaded = load_local_tools([f"{path}:double"])[0]

    assert loaded.name == "double"
    assert loaded.invoke({"value": 3}) == 6


def test_load_local_tool_rejects_non_tool_symbol(tmp_path: Path) -> None:
    path = write_tools_module(tmp_path)

    with pytest.raises(ToolLoadError, match="must name a BaseTool instance"):
        load_local_tools([f"{path}:NOT_A_TOOL"])


def test_load_local_tool_rejects_missing_symbol(tmp_path: Path) -> None:
    path = write_tools_module(tmp_path)

    with pytest.raises(ToolLoadError, match="must name a BaseTool instance"):
        load_local_tools([f"{path}:missing"])


def test_load_local_tools_executes_each_file_once(tmp_path: Path) -> None:
    path = tmp_path / "counted.py"
    path.write_text(
        TOOLS_MODULE + "\nimport builtins\nbuiltins.EXEC_COUNT = getattr(builtins, 'EXEC_COUNT', 0) + 1\n",
        encoding="utf-8",
    )

    tools = load_local_tools([f"{path}:double", f"{path}:double"])

    assert [tool.name for tool in tools] == ["double", "double"]
    assert tools[0] is tools[1]
    import builtins

    assert builtins.EXEC_COUNT == 1
    del builtins.EXEC_COUNT


def test_load_local_tool_rejects_missing_file(tmp_path: Path) -> None:
    path = tmp_path / "missing.py"

    with pytest.raises((ToolLoadError, FileNotFoundError)):
        load_local_tools([f"{path}:double"])
