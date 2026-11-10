"""Atomic file writes and shared hook identity naming (src/executor/utils.py)."""

from pathlib import Path

import pytest
from jsonschema.exceptions import SchemaError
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


def test_json_schema_to_pydantic_type_keeps_defaults_constraints_and_any_of() -> None:
    schema = {
        "type": "object",
        "required": ["values"],
        "properties": {
            "values": {
                "type": "array",
                "items": {"type": "number"},
                "minItems": 1,
                "maxItems": 3,
            },
            "count": {"type": "integer", "minimum": 1, "maximum": 20, "default": 3},
            "bias": {"anyOf": [{"type": "number"}, {"type": "null"}], "default": 0.0},
        },
    }

    model = json_schema_to_pydantic_type(schema, "Stats")

    instance = model.model_validate({"values": [1.0]})
    assert (instance.count, instance.bias) == (3, 0.0)
    assert model.model_validate({"values": [1.0], "bias": None}).bias is None
    properties = model.model_json_schema()["properties"]
    assert properties["values"]["minItems"] == 1
    assert properties["count"]["anyOf"][0]["maximum"] == 20
    with pytest.raises(ValidationError):
        model.model_validate({"values": []})


def _object_schema(properties: dict, required: list[str] | None = None, **extra) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        **extra,
    }


def test_json_schema_to_pydantic_type_maps_nullable_any_of() -> None:
    model = json_schema_to_pydantic_type(
        _object_schema(
            {"bias": {"anyOf": [{"type": "number"}, {"type": "null"}]}},
            ["bias"],
        ),
        "Nullable",
    )

    assert model.model_validate({"bias": 1.5}).bias == 1.5
    assert model.model_validate({"bias": None}).bias is None
    with pytest.raises(ValidationError):
        model.model_validate({"bias": "high"})


@pytest.mark.parametrize("keyword", ["anyOf", "oneOf"])
def test_json_schema_to_pydantic_type_maps_union_keywords(keyword: str) -> None:
    model = json_schema_to_pydantic_type(
        _object_schema(
            {"value": {keyword: [{"type": "string"}, {"type": "integer"}]}},
            ["value"],
        ),
        "Union",
    )

    assert model.model_validate({"value": "a"}).value == "a"
    assert model.model_validate({"value": 3}).value == 3
    with pytest.raises(ValidationError):
        model.model_validate({"value": [1]})


def test_json_schema_to_pydantic_type_applies_schema_defaults() -> None:
    model = json_schema_to_pydantic_type(
        _object_schema(
            {
                "with_default": {"type": "integer", "default": 7},
                "without_default": {"type": "string"},
            }
        ),
        "Defaults",
    )

    instance = model.model_validate({})

    assert instance.with_default == 7
    assert instance.without_default is None


def test_json_schema_to_pydantic_type_accepts_null_for_optional_fields() -> None:
    model = json_schema_to_pydantic_type(
        _object_schema(
            {"name": {"type": "string"}, "count": {"type": "integer", "default": 3}},
            ["name"],
        ),
        "NullOptional",
    )

    assert model.model_validate({"name": "x", "count": None}).count is None
    with pytest.raises(ValidationError):
        model.model_validate({"name": None})


def test_json_schema_to_pydantic_type_accepts_null_for_nested_optional_fields() -> None:
    model = json_schema_to_pydantic_type(
        _object_schema(
            {
                "child": _object_schema(
                    {"id": {"type": "integer"}, "tag": {"type": "string"}}, ["id"]
                )
            },
            ["child"],
        ),
        "Nested",
    )

    assert model.model_validate({"child": {"id": 1, "tag": None}}).child.tag is None
    with pytest.raises(ValidationError):
        model.model_validate({"child": {"id": None}})


def test_json_schema_to_pydantic_type_enforces_required_fields() -> None:
    model = json_schema_to_pydantic_type(
        _object_schema({"name": {"type": "string"}}, ["name"]),
        "Required",
    )

    with pytest.raises(ValidationError):
        model.model_validate({})


def test_json_schema_to_pydantic_type_enforces_and_exports_constraints() -> None:
    model = json_schema_to_pydantic_type(
        _object_schema(
            {
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 2,
                },
                "label": {"type": "string", "minLength": 2, "maxLength": 4},
                "score": {"type": "number", "minimum": 0, "maximum": 1},
            },
            ["tags", "label", "score"],
        ),
        "Constrained",
    )
    valid = {"tags": ["a"], "label": "ab", "score": 0.5}
    properties = model.model_json_schema()["properties"]

    assert model.model_validate(valid)
    assert properties["tags"]["minItems"] == 1
    assert properties["label"]["maxLength"] == 4
    assert properties["score"]["minimum"] == 0
    for invalid in (
        {**valid, "tags": []},
        {**valid, "tags": ["a", "b", "c"]},
        {**valid, "label": "a"},
        {**valid, "label": "abcde"},
        {**valid, "score": 1.5},
        {**valid, "score": -0.1},
    ):
        with pytest.raises(ValidationError):
            model.model_validate(invalid)


def test_json_schema_to_pydantic_type_enforces_pattern() -> None:
    model = json_schema_to_pydantic_type(
        _object_schema(
            {"code": {"type": "string", "pattern": "^[A-Z]{3}$"}},
            ["code"],
        ),
        "Pattern",
    )

    assert model.model_validate({"code": "ABC"}).code == "ABC"
    with pytest.raises(ValidationError, match="JSON Schema validation failed"):
        model.model_validate({"code": "abc"})


def test_json_schema_to_pydantic_type_resolves_enum_and_model_references() -> None:
    schema = {
        "type": "object",
        "required": ["trend", "buckets"],
        "properties": {
            "trend": {"$ref": "#/$defs/Trend"},
            "buckets": {
                "type": "array",
                "minItems": 1,
                "items": {"$ref": "#/$defs/Bucket"},
            },
        },
        "$defs": {
            "Trend": {"type": "string", "enum": ["up", "down", "flat"]},
            "Bucket": {
                "type": "object",
                "required": ["low", "count"],
                "properties": {
                    "low": {"type": "number"},
                    "count": {"type": "integer"},
                },
            },
        },
    }
    model = json_schema_to_pydantic_type(schema, "Stats")

    instance = model.model_validate(
        {"trend": "up", "buckets": [{"low": 0.0, "count": 2}]}
    )

    assert instance.trend == "up"
    assert instance.buckets[0].count == 2
    with pytest.raises(ValidationError):
        model.model_validate({"trend": "sideways", "buckets": [{"low": 0, "count": 1}]})
    with pytest.raises(ValidationError):
        model.model_validate({"trend": "up", "buckets": [{"low": 0}]})


def test_json_schema_to_pydantic_type_maps_nullable_type_list() -> None:
    model = json_schema_to_pydantic_type(
        _object_schema({"value": {"type": ["string", "null"]}}, ["value"]),
        "TypeList",
    )

    assert model.model_validate({"value": None}).value is None
    assert model.model_validate({"value": "x"}).value == "x"
    with pytest.raises(ValidationError):
        model.model_validate({"value": 1})


def test_json_schema_to_pydantic_type_maps_additional_properties() -> None:
    allowed = json_schema_to_pydantic_type(
        _object_schema({"a": {"type": "string"}}), "Allowed"
    )
    forbidden = json_schema_to_pydantic_type(
        _object_schema({"a": {"type": "string"}}, additionalProperties=False),
        "Forbidden",
    )

    assert allowed.model_validate({"a": "x", "b": 1}).model_dump()["b"] == 1
    with pytest.raises(ValidationError):
        forbidden.model_validate({"a": "x", "b": 1})


def test_json_schema_to_pydantic_type_rejects_non_local_references() -> None:
    schema = _object_schema({"a": {"$ref": "https://example.com/other.json"}})

    with pytest.raises(ValueError, match="non-local"):
        json_schema_to_pydantic_type(schema, "Remote")


def test_json_schema_to_pydantic_type_rejects_invalid_schema() -> None:
    with pytest.raises(SchemaError):
        json_schema_to_pydantic_type({"type": "not-a-type"}, "Broken")


def test_json_schema_to_pydantic_type_converts_mcp_tool_input_schema() -> None:
    schema = {
        "type": "object",
        "required": ["a"],
        "properties": {
            "a": {"type": "number", "description": "First number."},
            "b": {
                "anyOf": [{"type": "number"}, {"type": "null"}],
                "default": 0.0,
                "description": "Second number.",
            },
        },
    }
    model = json_schema_to_pydantic_type(schema, "addInput")

    assert model.model_validate({"a": 2}).b == 0.0
    assert model.model_validate({"a": 2, "b": None}).b is None
    assert model.model_json_schema()["properties"]["a"]["description"] == "First number."
    with pytest.raises(ValidationError):
        model.model_validate({"b": 1})
