from pathlib import Path

import pytest
from pydantic import ValidationError

from executor.graph import PolicyGraph
from executor.node import (
    NodeResult,
    NodeResultCategoryError,
    validate_node_result,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def graph() -> PolicyGraph:
    return PolicyGraph.load(ROOT / "schema" / "graph.example.json")


def test_node_result_accepts_bounded_unique_fields() -> None:
    result = NodeResult(
        summary="  Supported result.  ",
        evidence_refs=["  /inputs/case.md#L1  "],
        reason_codes=["supported"],
    )
    assert result.summary == "Supported result."
    assert result.evidence_refs == ["/inputs/case.md#L1"]


@pytest.mark.parametrize(
    "values",
    [
        {"summary": ""},
        {"summary": " "},
        {"summary": "x" * 10_001},
        {
            "summary": "Result",
            "evidence_refs": [
                f"/inputs/case.md#{index}"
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
    node = graph.node("extract_fields")
    valid = NodeResult(summary="Observed.", evidence_refs=["/inputs/case.md"])
    assert validate_node_result(valid, node) is valid
    with pytest.raises(NodeResultCategoryError, match="evidence"):
        validate_node_result(NodeResult(summary="Observed."), node)
    with pytest.raises(NodeResultCategoryError, match="must not"):
        validate_node_result(
            NodeResult(
                summary="Observed.",
                outcome="within_cap",
                evidence_refs=["/inputs/case.md"],
            ),
            node,
        )


def test_process_result_allows_optional_evidence_and_prohibits_outcome(
    graph: PolicyGraph,
) -> None:
    node = graph.node("prepare_review_note")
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
    node = graph.node("check_ei_cap")
    valid = NodeResult(
        summary="The amount is within the cap.",
        outcome="within_cap",
        evidence_refs=["/memory.md#year_to_date_ei"],
    )
    assert validate_node_result(valid, node) is valid
    with pytest.raises(NodeResultCategoryError, match="evidence"):
        validate_node_result(
            NodeResult(summary="Decision.", outcome="within_cap"),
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
