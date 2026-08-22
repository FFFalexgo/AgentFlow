import pytest
from pydantic import ValidationError

from executor.node import NodeResult
from executor.validation import NodeResultCategoryError, validate_node_result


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
        {"summary": "Result", "outcome": "INVALID_OUTCOME"},
        {"summary": "Result", "reason_codes": ["INVALID_CODE"]},
        {"summary": "Result", "unexpected": "field"},
    ],
)
def test_node_result_rejects_invalid_bounds(values: dict) -> None:
    with pytest.raises(ValidationError):
        NodeResult.model_validate(values)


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


def test_node_result_validates_state_keys_without_property_names_schema() -> None:
    schema = NodeResult.model_json_schema()
    state_schema = schema["properties"]["state_updates"]

    assert "propertyNames" not in state_schema
    assert "patternProperties" not in state_schema
    assert NodeResult(
        summary="Result",
        state_updates={"node_result.step_1": {"completed": True}},
    ).state_updates == {"node_result.step_1": {"completed": True}}
    with pytest.raises(ValidationError, match="invalid state key"):
        NodeResult(summary="Result", state_updates={"invalid key": True})


def test_observe_result_requires_evidence_and_prohibits_outcome() -> None:
    node = {"category": "observe"}
    valid = NodeResult(
        summary="Observed.",
        evidence_refs=["/request/files/case.md"],
    )
    assert validate_node_result(valid, node) is valid
    with pytest.raises(
        NodeResultCategoryError,
        match=r"runtime_state\.<field>.*node_result\.<node_id>",
    ):
        validate_node_result(NodeResult(summary="Observed."), node)
    with pytest.raises(NodeResultCategoryError, match="must not"):
        validate_node_result(
            NodeResult(
                summary="Observed.",
                outcome="valid",
                evidence_refs=["/request/files/case.md"],
            ),
            node,
        )


def test_process_result_allows_optional_evidence_and_prohibits_outcome() -> None:
    node = {"category": "process"}
    valid = NodeResult(summary="Prepared note.")
    assert validate_node_result(valid, node) is valid
    with pytest.raises(NodeResultCategoryError, match="must not"):
        validate_node_result(
            NodeResult(summary="Prepared note.", outcome="complete"),
            node,
        )
def test_decide_result_requires_evidence_and_declared_outcome() -> None:
    node = {"category": "decide", "branches": {"valid": {}}}
    valid = NodeResult(
        summary="The EI rule is valid.",
        outcome="valid",
        evidence_refs=["runtime-state:year_to_date_ei"],
    )
    assert validate_node_result(valid, node) is valid
    with pytest.raises(
        NodeResultCategoryError,
        match=r"runtime_state\.<field>.*node_result\.<node_id>",
    ):
        validate_node_result(
            NodeResult(summary="Decision.", outcome="valid"),
            node,
        )
    with pytest.raises(NodeResultCategoryError, match="must be one of"):
        validate_node_result(
            NodeResult(
                summary="Decision.",
                outcome="undeclared",
                evidence_refs=["runtime-state:value"],
            ),
            node,
        )
