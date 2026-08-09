from pathlib import Path

import pytest
from pydantic import ValidationError

from executor.graph import PolicyGraph
from executor.node import NodeResult
from executor.validation import NodeResultCategoryError, validate_node_result

ROOT = Path(__file__).resolve().parents[2]
POLICY_PACKAGE = ROOT / "fixtures" / "paystub"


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


def test_observe_result_requires_evidence_and_prohibits_outcome(
    graph: PolicyGraph,
) -> None:
    node = graph.node("check_3_1_expected_field_presence")
    valid = NodeResult(
        summary="Observed.",
        evidence_refs=["/request/files/case.md"],
    )
    assert validate_node_result(valid, node) is valid
    with pytest.raises(NodeResultCategoryError, match="evidence"):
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


def test_process_result_allows_optional_evidence_and_prohibits_outcome(
    graph: PolicyGraph,
) -> None:
    node = graph.node("check_1_1_side_by_side_template")
    valid = NodeResult(summary="Prepared note.")
    assert validate_node_result(valid, node) is valid
    with pytest.raises(NodeResultCategoryError, match="must not"):
        validate_node_result(
            NodeResult(summary="Prepared note.", outcome="complete"),
            node,
        )
def test_decide_result_requires_evidence_and_declared_outcome(
    graph: PolicyGraph,
) -> None:
    node = graph.node("check_4_11_ei_annual_limit")
    valid = NodeResult(
        summary="The EI rule is valid.",
        outcome="valid",
        evidence_refs=["/memory.md#year_to_date_ei"],
    )
    assert validate_node_result(valid, node) is valid
    with pytest.raises(NodeResultCategoryError, match="evidence"):
        validate_node_result(
            NodeResult(summary="Decision.", outcome="valid"),
            node,
        )
    with pytest.raises(NodeResultCategoryError, match="must be one of"):
        validate_node_result(
            NodeResult(
                summary="Decision.",
                outcome="undeclared",
                evidence_refs=["/memory.md#value"],
            ),
            node,
        )
