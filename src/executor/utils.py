"""Shared executor utility functions."""

import os
import tempfile
from pathlib import Path
from typing import Any, Literal

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as JSONSchemaValidationError
from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator

from executor.types import HookPhase

_JSON_SCALAR_TYPES: dict[str, type] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
}

# Pattern is omitted: ECMA regexes may not compile under pydantic's Rust engine.
_FIELD_CONSTRAINT_KEYWORDS: dict[str, dict[str, str]] = {
    "array": {"min_length": "minItems", "max_length": "maxItems"},
    "string": {"min_length": "minLength", "max_length": "maxLength"},
    "integer": {"ge": "minimum", "le": "maximum"},
    "number": {"ge": "minimum", "le": "maximum"},
}


def format_hook_id(phase: HookPhase, node_id: str | None) -> str:
    """Return the execution-unique identity of one hook slot."""

    return phase if node_id is None else f"{phase}.{node_id}"


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically replace one file's content with fsynced temp-file swap."""

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(content)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, path)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise


def json_schema_to_pydantic_type(
    schema: dict[str, Any],
    model_name: str,
) -> Any:
    """Convert and enforce a JSON Schema as a Pydantic-compatible Python type."""

    Draft202012Validator.check_schema(schema)
    return _json_schema_to_pydantic_type(
        schema,
        model_name,
        schema,
        validation_schema=_allow_null_for_optional_properties(schema),
    )


def _allow_null_for_optional_properties(schema: Any) -> Any:
    """Return a copy of `schema` where every non-required property also accepts null.

    The generated field types already accept None for optionals; the source
    schema used for validation has to agree.
    """

    if not isinstance(schema, dict):
        return schema
    result = dict(schema)
    for keyword in ("anyOf", "oneOf"):
        if keyword in result:
            result[keyword] = [_allow_null_for_optional_properties(item) for item in result[keyword]]
    if "items" in result:
        result["items"] = _allow_null_for_optional_properties(result["items"])
    if "$defs" in result:
        result["$defs"] = {
            name: _allow_null_for_optional_properties(definition)
            for name, definition in result["$defs"].items()
        }
    if "properties" in result:
        required = set(result.get("required", []))
        result["properties"] = {
            key: (
                _allow_null_for_optional_properties(prop)
                if key in required
                else {"anyOf": [_allow_null_for_optional_properties(prop), {"type": "null"}]}
            )
            for key, prop in result["properties"].items()
        }
    return result


def _resolve_local_json_schema_reference(
    reference: str,
    root: dict[str, Any],
) -> dict[str, Any]:
    """Resolve one local JSON Schema reference against the root schema."""

    if not reference.startswith("#/"):
        raise ValueError(
            f"Unsupported non-local schema reference: {reference}"
        )
    target: Any = root
    for token in reference[2:].split("/"):
        token = token.replace("~1", "/").replace("~0", "~")
        target = target[token]
    return target


def _json_schema_to_pydantic_type(
    schema: Any,
    model_name: str,
    root: dict[str, Any],
    *,
    validation_schema: dict[str, Any] | None = None,
) -> Any:
    """Map one JSON Schema fragment to a Python/Pydantic type."""

    if not isinstance(schema, dict):
        return Any
    if "$ref" in schema:
        return _json_schema_to_pydantic_type(
            _resolve_local_json_schema_reference(schema["$ref"], root),
            model_name,
            root,
            validation_schema=validation_schema,
        )
    for keyword in ("anyOf", "oneOf"):
        if keyword in schema:
            options = [item for item in schema[keyword] if item != {"type": "null"}]
            resolved = None
            for index, option in enumerate(options):
                mapped = _json_schema_to_pydantic_type(
                    option,
                    f"{model_name}_{index}",
                    root,
                )
                resolved = mapped if resolved is None else resolved | mapped
            if resolved is None:
                resolved = Any
            return resolved | None if len(options) < len(schema[keyword]) else resolved
    json_type = schema.get("type")
    if isinstance(json_type, list):
        members = [item for item in json_type if item != "null"]
        resolved: Any = None
        for member in members:
            mapped = _json_schema_to_pydantic_type(
                {**schema, "type": member},
                model_name,
                root,
            )
            resolved = mapped if resolved is None else resolved | mapped
        if resolved is None:
            resolved = Any
        return resolved | None if "null" in json_type else resolved
    if json_type == "array":
        item_type = _json_schema_to_pydantic_type(
            schema.get("items", {}),
            f"{model_name}_item",
            root,
        )
        return list[item_type]
    if "enum" in schema and json_type in (None, "string"):
        choices = tuple(value for value in schema["enum"] if isinstance(value, str))
        return Literal[choices] if choices else str
    if json_type == "object" or (
        json_type is None and "properties" in schema
    ):
        return _json_schema_object_to_pydantic_model(
            schema,
            model_name,
            root,
            validation_schema=validation_schema,
        )
    return _JSON_SCALAR_TYPES.get(json_type, Any)


def _json_schema_object_to_pydantic_model(
    schema: dict[str, Any],
    model_name: str,
    root: dict[str, Any],
    *,
    validation_schema: dict[str, Any] | None = None,
) -> type[BaseModel]:
    """Build a Pydantic model for one JSON Schema object fragment."""

    properties: dict[str, Any] = schema.get("properties", {})
    required = set(schema.get("required", []))
    definitions: dict[str, Any] = {}
    for key, subschema in properties.items():
        field_type = _json_schema_to_pydantic_type(
            subschema,
            f"{model_name}_{key}",
            root,
        )
        fragment = subschema if isinstance(subschema, dict) else {}
        field_options: dict[str, Any] = {"description": fragment.get("description")}
        fragment_type = fragment.get("type")
        for option, keyword in _FIELD_CONSTRAINT_KEYWORDS.get(
            fragment_type if isinstance(fragment_type, str) else "", {}
        ).items():
            if keyword in fragment:
                field_options[option] = fragment[keyword]
        if key in required:
            definitions[key] = (field_type, Field(**field_options))
        else:
            definitions[key] = (
                field_type | None,
                Field(default=fragment.get("default"), **field_options),
            )
    extra = "forbid" if schema.get("additionalProperties") is False else "allow"
    validators = {}
    if validation_schema is not None:
        validator = Draft202012Validator(validation_schema)

        @model_validator(mode="before")
        @classmethod
        def validate_source_schema(cls, value: Any) -> Any:
            raw = (
                value.model_dump(mode="json", exclude_unset=True)
                if isinstance(value, BaseModel)
                else value
            )
            try:
                validator.validate(raw)
            except JSONSchemaValidationError as error:
                raise ValueError(
                    f"JSON Schema validation failed at {error.json_path}: "
                    f"{error.message}"
                ) from error
            return value

        validators["validate_source_schema"] = validate_source_schema
    return create_model(
        model_name,
        __config__=ConfigDict(extra=extra),
        __validators__=validators,
        **definitions,
    )
