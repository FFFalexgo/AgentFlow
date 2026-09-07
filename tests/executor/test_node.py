from pathlib import Path

import pytest
from pydantic import ValidationError

from executor.graph import PolicyGraph
from executor.node import DecideResult, NodeResult, ObserveResult, ProcessResult
from executor.validation import NodeResultCategoryError, validate_node_result

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub" / "package"


@pytest.fixture
def graph() -> PolicyGraph:
    return PolicyGraph.load(POLICY_PACKAGE)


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


def test_observe_result_requires_evidence(
    graph: PolicyGraph,
) -> None:
    node = graph.node("capture_expected_fields")
    valid = ObserveResult(
        summary="Observed.",
        evidence_refs=["/request/files/case.md"],
    )
    assert validate_node_result(valid, node) is valid
    with pytest.raises(NodeResultCategoryError, match="evidence"):
        validate_node_result(ObserveResult(summary="Observed."), node)


def test_process_result_allows_optional_evidence(
    graph: PolicyGraph,
) -> None:
    node = graph.node("check_current_base_pay")
    valid = ProcessResult(summary="Prepared note.")
    assert validate_node_result(valid, node) is valid


def test_decide_result_requires_evidence_and_declared_outcome() -> None:
    node = {
        "category": "decide",
        "branches": {
            "valid": {"description": "Evidence supports the check.", "next": []},
            "invalid": {"description": "Evidence fails the check.", "next": []},
        },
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
