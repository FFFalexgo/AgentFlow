"""Overlay tool loading from graph-local source files."""

from pathlib import Path

import pytest

from executor.tool import ToolLoadError, load_tool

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


def test_load_tool_resolves_file_based_tool(tmp_path: Path) -> None:
    path = write_tools_module(tmp_path)

    loaded = load_tool(f"{path}:double")

    assert loaded.name == "double"
    assert loaded.invoke({"value": 3}) == 6


def test_load_tool_rejects_non_tool_symbol(tmp_path: Path) -> None:
    path = write_tools_module(tmp_path)

    with pytest.raises(ToolLoadError, match="must name a BaseTool instance"):
        load_tool(f"{path}:NOT_A_TOOL")


def test_load_tool_rejects_missing_symbol(tmp_path: Path) -> None:
    path = write_tools_module(tmp_path)

    with pytest.raises(ToolLoadError, match="must name a BaseTool instance"):
        load_tool(f"{path}:missing")


def test_load_tool_rejects_missing_file(tmp_path: Path) -> None:
    path = tmp_path / "missing.py"

    with pytest.raises((ToolLoadError, FileNotFoundError)):
        load_tool(f"{path}:double")
