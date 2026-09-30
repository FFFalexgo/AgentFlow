import pytest
from pydantic import ValidationError

from executor.node import (
    DecideResult,
    NodeResult,
    ObserveResult,
    ProcessResult,
    build_node_result_model,
)
from executor.validation import NodeResultCategoryError, validate_node_result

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


def test_node_result_has_no_outcome_field() -> None:
    with pytest.raises(ValidationError):
        NodeResult.model_validate({"summary": "Result", "outcome": "valid"})


@pytest.mark.parametrize(
    "model",
    [ObserveResult, ProcessResult],
)
def test_non_decision_results_reject_outcome(
    model: type[NodeResult],
) -> None:
    """Observe/Process results cannot carry `outcome`; it isn't in their schema."""

    with pytest.raises(ValidationError):
        model.model_validate({"summary": "Result", "outcome": "valid"})


def test_decide_result_rejects_malformed_outcome() -> None:
    with pytest.raises(ValidationError):
        DecideResult.model_validate(
            {"summary": "Result", "outcome": "INVALID_OUTCOME"}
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
    with pytest.raises(NodeResultCategoryError, match="evidence"):
        validate_node_result(ObserveResult(summary="Observed."), node)


def test_process_result_allows_optional_evidence() -> None:
    node = {"category": "process"}
    valid = ProcessResult(summary="Prepared note.")
    assert validate_node_result(valid, node) is valid


def test_decide_result_requires_evidence_and_declared_outcome() -> None:
    node = {
        "category": "decide",
        "branches": {"valid": ["next"], "invalid": ["next"]},
    }
    valid = DecideResult(
        summary="The EI rule is valid.",
        outcome="valid",
        evidence_refs=["/memory.md#year_to_date_ei"],
    )
    assert validate_node_result(valid, node) is valid
    with pytest.raises(NodeResultCategoryError, match="evidence"):
        validate_node_result(
            DecideResult(summary="Decision.", outcome="valid"),
            node,
        )
    with pytest.raises(NodeResultCategoryError, match="must be one of"):
        validate_node_result(
            DecideResult(
                summary="Decision.",
                outcome="undeclared",
                evidence_refs=["/memory.md#value"],
            ),
            node,
        )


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
