"""Atomic file writes and shared hook identity naming (src/executor/utils.py)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from executor.utils import (
    atomic_write_text,
    format_hook_id,
    json_schema_to_pydantic_type,
)


def test_format_hook_id_includes_node_id_when_present() -> None:
    assert format_hook_id("pre_node", "check_a") == "pre_node.check_a"


def test_format_hook_id_omits_node_id_for_graph_hooks() -> None:
    assert format_hook_id("pre_run", None) == "pre_run"


def test_atomic_write_text_creates_and_overwrites_file(tmp_path: Path) -> None:
    path = tmp_path / "memory.md"
    atomic_write_text(path, "first\n")
    assert path.read_text(encoding="utf-8") == "first\n"

    atomic_write_text(path, "second\n")
    assert path.read_text(encoding="utf-8") == "second\n"


def test_atomic_write_text_leaves_no_temp_file_behind(tmp_path: Path) -> None:
    path = tmp_path / "memory.md"
    atomic_write_text(path, "content\n")
    assert [item.name for item in tmp_path.iterdir()] == ["memory.md"]


def test_atomic_write_text_does_not_partially_write_on_failure(
    tmp_path: Path,
) -> None:
    missing_directory = tmp_path / "missing" / "memory.md"
    with pytest.raises(OSError):
        atomic_write_text(missing_directory, "content\n")
    assert not missing_directory.exists()
    assert list(tmp_path.iterdir()) == []


def test_json_schema_to_pydantic_type_resolves_local_references() -> None:
    schema = {
        "type": "object",
        "additionalProperties": False,
        "required": ["entry"],
        "properties": {
            "entry": {"$ref": "#/$defs/entry"},
        },
        "$defs": {
            "entry": {
                "type": "object",
                "required": ["value"],
                "properties": {"value": {"type": "number"}},
            }
        },
    }

    model = json_schema_to_pydantic_type(schema, "Payload")

    assert model.model_validate({"entry": {"value": 1.5}}).entry.value == 1.5
    with pytest.raises(ValidationError):
        model.model_validate({"entry": {"value": 1.5}, "extra": True})


@pytest.mark.parametrize(
    "payload",
    [
        {"delivery_method": "mail", "confirmed_email": "null"},
        {"delivery_method": "mail", "confirmed_email": ""},
        {"delivery_method": "email", "confirmed_email": None},
        {"delivery_method": "fax", "confirmed_email": None},
    ],
)
def test_json_schema_to_pydantic_type_enforces_source_schema(
    payload: dict,
) -> None:
    schema = {
        "type": "object",
        "required": ["delivery_method", "confirmed_email"],
        "properties": {
            "delivery_method": {
                "type": "string",
                "enum": ["email", "mail"],
            },
            "confirmed_email": {
                "type": ["string", "null"],
                "minLength": 1,
                "pattern": "\\S",
            },
        },
        "if": {
            "properties": {"delivery_method": {"const": "email"}},
            "required": ["delivery_method"],
        },
        "then": {
            "properties": {"confirmed_email": {"type": "string"}},
        },
        "else": {
            "properties": {"confirmed_email": {"type": "null"}},
        },
    }
    model = json_schema_to_pydantic_type(schema, "Delivery")

    with pytest.raises(ValidationError, match="JSON Schema validation failed"):
        model.model_validate(payload)

    assert model.model_validate(
        {"delivery_method": "mail", "confirmed_email": None}
    ).confirmed_email is None
    assert model.model_validate(
        {
            "delivery_method": "email",
            "confirmed_email": "customer@example.com",
        }
    ).confirmed_email == "customer@example.com"
