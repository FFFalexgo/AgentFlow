"""Overlay tool loading from graph-local source files."""

import json
from pathlib import Path
from typing import Any

import pytest
from langchain_core.tools import tool
from pydantic import BaseModel, Field, ValidationError

from executor.tool.tool import (
    ToolLoadError,
    ToolNonRecoverableException,
    ToolRecoverableException,
    enable_recoverable_arguments,
    load_tool,
    robust_tool,
    with_output_schema,
)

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


class DoubleResult(BaseModel):
    """Doubled value."""

    doubled: float = Field(description="Twice the input value.")


def test_with_output_schema_appends_schema_to_description() -> None:
    @with_output_schema(DoubleResult)
    @tool("double", parse_docstring=True)
    def double(value: float) -> dict[str, Any]:
        """Double a number.

        Args:
            value: The number to double.
        """

        return DoubleResult(doubled=value * 2).model_dump()

    schema_text = json.dumps(DoubleResult.model_json_schema(), ensure_ascii=False)
    assert double.description.startswith("Double a number.")
    assert schema_text in double.description
    assert double.args["value"]["description"] == "The number to double."
    assert double.invoke({"value": 3}) == {"doubled": 6.0}


def test_with_output_schema_rejects_output_that_does_not_match() -> None:
    @with_output_schema(DoubleResult)
    @tool("double")
    def double(value: float) -> dict[str, Any]:
        """Double a number."""

        return {"result": value * 2}

    with pytest.raises(ToolNonRecoverableException, match="does not match DoubleResult"):
        double.invoke({"value": 3})


def test_with_output_schema_normalizes_a_returned_model() -> None:
    @with_output_schema(DoubleResult)
    @tool("double")
    def double(value: float) -> Any:
        """Double a number."""

        return DoubleResult(doubled=value * 2)

    assert double.invoke({"value": 3}) == {"doubled": 6.0}


def test_with_output_schema_passes_recoverable_errors_through() -> None:
    @robust_tool("double", output_model=DoubleResult)
    def double(value: float) -> Any:
        """Double a number."""

        raise ToolRecoverableException("value must be positive")

    assert double.invoke({"value": -1}) == "ERROR: value must be positive"


def test_enable_recoverable_arguments_returns_bad_arguments_as_output() -> None:
    @tool("double")
    def double(value: float) -> float:
        """Double a number."""

        return value * 2

    with pytest.raises(ValidationError):
        double.invoke({})

    enable_recoverable_arguments([double])

    result = double.invoke({})
    assert isinstance(result, str)
    assert result.startswith("ERROR: ")
    assert "value" in result


def test_robust_tool_without_output_model_returns_plain_string() -> None:
    @robust_tool("double")
    def double(value: float) -> str:
        """Double a number."""

        return str(value * 2)

    assert double.name == "double"
    assert double.invoke({"value": 3}) == "6.0"


def test_robust_tool_reports_recoverable_errors_without_an_output_model() -> None:
    @robust_tool("double")
    def double(value: float) -> str:
        """Double a number."""

        if value < 0:
            raise ToolRecoverableException("value must be non-negative")
        return str(value * 2)

    assert double.invoke({"value": -1}) == "ERROR: value must be non-negative"


def test_robust_tool_with_output_model_validates_and_appends_schema() -> None:
    @robust_tool("double", output_model=DoubleResult, parse_docstring=True)
    def double(value: float) -> dict[str, Any]:
        """Double a number.

        Args:
            value: The number to double.
        """

        return DoubleResult(doubled=value * 2).model_dump()

    schema_text = json.dumps(DoubleResult.model_json_schema(), ensure_ascii=False)
    assert schema_text in double.description
    assert double.invoke({"value": 3}) == {"doubled": 6.0}


def test_robust_tool_ignores_output_model_without_parse_docstring() -> None:
    """`output_model` only takes effect alongside `parse_docstring=True`."""

    @robust_tool("double", output_model=DoubleResult)
    def double(value: float) -> dict[str, Any]:
        """Double a number."""

        return DoubleResult(doubled=value * 2).model_dump()

    assert double.description == "Double a number."
    assert double.invoke({"value": 3}) == {"doubled": 6.0}


def test_robust_tool_parse_docstring_reaches_args_schema() -> None:
    @robust_tool("double", parse_docstring=True)
    def double(value: float) -> str:
        """Double a number.

        Args:
            value: The number to double.
        """

        return str(value * 2)

    assert double.args["value"]["description"] == "The number to double."


def test_robust_tool_error_boundary_false_lets_exceptions_propagate() -> None:
    @robust_tool("double", error_boundary=False)
    def double(value: float) -> str:
        """Double a number."""

        raise ToolRecoverableException("value must be non-negative")

    with pytest.raises(ToolRecoverableException):
        double.invoke({"value": -1})
