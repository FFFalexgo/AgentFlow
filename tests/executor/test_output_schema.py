from pathlib import Path

import pytest
from pydantic import ValidationError

from executor.node import NodeResult, build_node_result_model
from executor.prompt import assemble_node_instruction

ROOT = Path(__file__).resolve().parents[2]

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


def test_build_model_is_node_result_subclass_enforcing_schema() -> None:
    model = build_node_result_model("check_current_base_pay", CALC_SCHEMA)
    assert issubclass(model, NodeResult)
    instance = model.model_validate(
        {
            "summary": "Recomputed.",
            "structured_result": {
                "calculation": "1 = 1",
                "stated": "",
                "valid": True,
                "sources": {"Regular_Pay": "1"},
            },
        }
    )
    dumped = instance.model_dump(exclude_none=True, by_alias=True)
    assert dumped["structured_result"]["sources"] == {"Regular_Pay": "1"}


def test_build_model_accepts_union_typed_stated() -> None:
    model = build_node_result_model("n", CALC_SCHEMA)
    numeric = model.model_validate(
        {
            "summary": "s",
            "structured_result": {
                "calculation": "",
                "stated": 5.0,
                "valid": True,
                "sources": {},
            },
        }
    )
    assert numeric.structured_result.stated == 5.0


def test_build_model_requires_structured_result() -> None:
    model = build_node_result_model("n", CALC_SCHEMA)
    with pytest.raises(ValidationError):
        model.model_validate({"summary": "s"})


def test_build_model_rejects_missing_required_field() -> None:
    model = build_node_result_model("n", CALC_SCHEMA)
    with pytest.raises(ValidationError):
        model.model_validate(
            {"summary": "s", "structured_result": {"valid": True}}
        )


def test_build_model_resolves_local_refs() -> None:
    model = build_node_result_model("check_ei", REF_SCHEMA)
    instance = model.model_validate(
        {
            "summary": "s",
            "structured_result": {
                "Current_EI": {"present": True, "value": "38.65"},
                "valid": True,
            },
        }
    )
    assert instance.structured_result.Current_EI.value == "38.65"


def test_prompt_injects_output_schema() -> None:
    text = assemble_node_instruction(
        node_id="check_current_base_pay",
        attempt=1,
        node=PROCESS_NODE,
        graph_guidance="",
        node_guidance="",
        output_schema=CALC_SCHEMA,
    )
    assert "## Required output schema" in text
    assert "structured_result" in text


def test_prompt_omits_output_schema_when_absent() -> None:
    text = assemble_node_instruction(
        node_id="check_current_base_pay",
        attempt=1,
        node=PROCESS_NODE,
        graph_guidance="",
        node_guidance="",
    )
    assert "Required output schema" not in text
