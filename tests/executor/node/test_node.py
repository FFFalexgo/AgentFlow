from pathlib import Path

import pytest
from langchain.agents.structured_output import ToolStrategy
from pydantic import ValidationError

from executor.node.node import (
    DecideResult,
    NodeExecutionSpec,
    NodeResult,
    ObserveResult,
    ProcessResult,
    build_node_result_model,
)
from executor.validation import NodeResultCategoryError, validate_node_result
from tests.executor.runtime_helpers import create_workspace, node as synthetic_node

TOOLS_MODULE = '''
from langchain_core.tools import tool


@tool("double")
def double(value: float) -> float:
    """Double a number."""

    return value * 2
'''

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


def test_node_result_accepts_bounded_unique_fields() -> None:
    result = NodeResult(
        summary="  Supported result.  ",
        evidence_refs=["  /request/files/case.md#L1  "],
        reason_codes=["supported"],
    )
    assert result.summary == "Supported result."
    assert result.evidence_refs == ["/request/files/case.md#L1"]


@pytest.mark.parametrize(
    "values",
    [
        {"summary": ""},
        {"summary": " "},
        {"summary": "x" * 10_001},
        {
            "summary": "Result",
            "evidence_refs": [
                f"/request/files/case.md#{index}"
                for index in range(51)
            ],
        },
        {"summary": "Result", "reason_codes": ["INVALID_CODE"]},
        {"summary": "Result", "unexpected": "field"},
    ],
)
def test_node_result_rejects_invalid_bounds(values: dict) -> None:
    with pytest.raises(ValidationError):
        NodeResult.model_validate(values)


def test_node_result_has_no_decision_field() -> None:
    with pytest.raises(ValidationError):
        NodeResult.model_validate({"summary": "Result", "decision": "valid"})


@pytest.mark.parametrize(
    "model",
    [ObserveResult, ProcessResult],
)
def test_non_decision_results_reject_decision(
    model: type[NodeResult],
) -> None:
    """Observe/Process results cannot carry `decision`; it isn't in their schema."""

    with pytest.raises(ValidationError):
        model.model_validate({"summary": "Result", "decision": "valid"})


def test_decide_result_rejects_malformed_decision() -> None:
    with pytest.raises(ValidationError):
        DecideResult.model_validate(
            {"summary": "Result", "decision": "INVALID_DECISION"}
        )


@pytest.mark.parametrize(
    "field",
    ["evidence_refs", "reason_codes"],
)
def test_node_result_rejects_duplicate_list_values(field: str) -> None:
    with pytest.raises(ValidationError, match=f"{field} must be unique"):
        NodeResult.model_validate(
            {
                "summary": "Result",
                field: ["duplicate", "duplicate"],
            }
        )


def test_observe_result_requires_evidence() -> None:
    node = {"category": "observe"}
    valid = ObserveResult(
        summary="Observed.",
        evidence_refs=["/request/files/case.md"],
    )
    assert validate_node_result(valid, node) is valid
    with pytest.raises(ValidationError):
        ObserveResult(summary="Observed.")


def test_process_result_allows_optional_evidence() -> None:
    node = {"category": "process"}
    valid = ProcessResult(summary="Prepared note.")
    assert validate_node_result(valid, node) is valid


def test_decide_result_requires_evidence_and_declared_decision() -> None:
    node = {
        "category": "decide",
        "branches": {"valid": ["next"], "invalid": ["next"]},
    }
    valid = DecideResult(
        summary="The EI rule is valid.",
        decision="valid",
        evidence_refs=["/memory.md#year_to_date_ei"],
    )
    assert validate_node_result(valid, node) is valid
    with pytest.raises(ValidationError):
        DecideResult(summary="Decision.", decision="valid")
    with pytest.raises(NodeResultCategoryError, match="must be one of"):
        validate_node_result(
            DecideResult(
                summary="Decision.",
                decision="undeclared",
                evidence_refs=["/memory.md#value"],
            ),
            node,
        )


def test_build_model_is_node_result_subclass_enforcing_schema() -> None:
    model = build_node_result_model("check_current_base_pay", CALC_SCHEMA)
    assert issubclass(model, NodeResult)
    assert model.__name__ == "Submit_Result_check_current_base_pay"
    assert model.__doc__ == (
        "Submit the final result for this graph node. Call this tool exactly "
        "once when the node's work is complete. A successful call terminates "
        "the node."
    )
    strategy_spec = ToolStrategy(model).schema_specs[0]
    assert strategy_spec.name == "Submit_Result_check_current_base_pay"
    assert strategy_spec.description == model.__doc__
    assert strategy_spec.json_schema["properties"]["structured_result"][
        "description"
    ] == (
        "Required domain payload matching the node's output schema. Pass this "
        "object as the top-level structured_result tool argument alongside "
        "summary; never encode it inside summary."
    )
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


@pytest.mark.parametrize("base_model", [ObserveResult, ProcessResult, DecideResult])
def test_build_model_without_output_schema_keeps_category_contract(
    base_model: type[NodeResult],
) -> None:
    model = build_node_result_model("plain", base_model=base_model)
    assert issubclass(model, base_model)
    assert model.__name__ == "Submit_Result_plain"
    assert model.__doc__ == (
        "Submit the final result for this graph node. Call this tool exactly "
        "once when the node's work is complete. A successful call terminates "
        "the node."
    )
    # A node without an output schema must not advertise structured_result at
    # all: the field reaches the model as a tool parameter, and a null-only
    # parameter is noise in every Submit_Result_* schema.
    assert "structured_result" not in model.model_fields
    with pytest.raises(ValidationError):
        model.model_validate(
            {
                "summary": "Done.",
                "evidence_refs": ["memory:x"],
                "structured_result": {"count": 1},
            }
        )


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


def test_node_execution_spec_exposes_configured_tool_references(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["with_tool"],
        nodes={
            "with_tool": synthetic_node("process", next_nodes=["without_tool"]),
            "without_tool": synthetic_node("process"),
        },
        node_local_tools={"with_tool": ["tools/runtime_tools.py:double"]},
        tools_module=TOOLS_MODULE,
    )
    with_tool = NodeExecutionSpec(workspace=workspace, node_id="with_tool")
    without_tool = NodeExecutionSpec(workspace=workspace, node_id="without_tool")
    assert with_tool.local_tool_references == ("tools/runtime_tools.py:double",)
    assert without_tool.local_tool_references == ()


def test_node_execution_spec_exposes_configured_mcp_tool_references(
    tmp_path: Path,
) -> None:
    workspace, _ = create_workspace(
        tmp_path,
        entries=["with_tool"],
        nodes={
            "with_tool": synthetic_node("process", next_nodes=["without_tool"]),
            "without_tool": synthetic_node("process"),
        },
        node_mcp_tools={"with_tool": ["paystub:compute_net_pay"]},
    )
    with_tool = NodeExecutionSpec(workspace=workspace, node_id="with_tool")
    without_tool = NodeExecutionSpec(workspace=workspace, node_id="without_tool")
    assert with_tool.mcp_tool_references == ("paystub:compute_net_pay",)
    assert with_tool.local_tool_references == ()
    assert without_tool.mcp_tool_references == ()
