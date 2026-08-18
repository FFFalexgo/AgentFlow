import pytest
from jsonschema import Draft202012Validator

from executor.node import build_node_result_schema
from executor.prompt import assemble_node_instruction
from executor.validation import ValidationError, validate_structured_result

CALC_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["calculation", "stated", "valid", "sources"],
    "properties": {
        "calculation": {"type": "string"},
        "stated": {"type": ["number", "string"]},
        "valid": {"type": "boolean"},
        "sources": {"type": "object"},
    },
}

REF_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["Current_EI", "valid"],
    "properties": {
        "Current_EI": {"$ref": "#/$defs/field_entry"},
        "valid": {"type": "boolean"},
    },
    "$defs": {
        "field_entry": {
            "type": "object",
            "additionalProperties": False,
            "required": ["present", "value"],
            "properties": {
                "present": {"type": "boolean"},
                "value": {"type": "string"},
            },
        }
    },
}

PROCESS_NODE = {
    "category": "process",
    "prompt": "Recalculate the value.",
    "result_requirement": "Summarize the check.",
}


def test_result_schema_requires_matching_structured_result() -> None:
    schema = build_node_result_schema(CALC_SCHEMA)
    validator = Draft202012Validator(schema)
    valid = {
        "summary": "Recomputed.",
        "structured_result": {
            "calculation": "1 = 1",
            "stated": 5.0,
            "valid": True,
            "sources": {},
        },
    }
    assert not list(validator.iter_errors(valid))
    assert list(validator.iter_errors({"summary": "Missing."}))


def test_structured_result_validation_uses_json_schema_refs() -> None:
    validate_structured_result(
        {
            "Current_EI": {"present": True, "value": "38.65"},
            "valid": True,
        },
        REF_SCHEMA,
    )
    with pytest.raises(ValidationError):
        validate_structured_result(
            {"Current_EI": {"present": True}, "valid": True},
            REF_SCHEMA,
        )


def test_prompt_includes_schema_only_when_present() -> None:
    with_schema = assemble_node_instruction(
        node_id="check_current_base_pay",
        attempt=1,
        node=PROCESS_NODE,
        graph_guidance="",
        node_guidance="",
        output_schema=CALC_SCHEMA,
    )
    without_schema = assemble_node_instruction(
        node_id="check_current_base_pay",
        attempt=1,
        node=PROCESS_NODE,
        graph_guidance="",
        node_guidance="",
    )
    assert "## Required output schema" in with_schema
    assert "structured_result" in with_schema
    assert "Required output schema" not in without_schema
