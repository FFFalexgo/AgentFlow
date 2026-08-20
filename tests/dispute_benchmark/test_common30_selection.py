import json
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[2]
CASE_SET_PATH = PROJECT_ROOT / "fixtures" / "dispute_policy_common30.json"
SOURCE_SUITE_PATH = PROJECT_ROOT / "fixtures" / "dispute_policy_cases"


def test_common30_case_set_is_a_valid_frequency_prioritized_subset() -> None:
    case_set = json.loads(CASE_SET_PATH.read_text(encoding="utf-8"))
    cases = case_set["cases"]
    case_ids = [case["case_id"] for case in cases]
    source_case_ids = {path.stem for path in SOURCE_SUITE_PATH.glob("*.json")}

    assert case_set["dataset_id"] == "cce0001_dispute_common30"
    assert case_set["source_suite_size"] == 50
    assert len(cases) == 30
    assert len(case_ids) == len(set(case_ids))
    assert set(case_ids) <= source_case_ids
    assert {case["frequency_tier"] for case in cases} <= {"high", "medium"}
    assert all(case["selection_reason"] for case in cases)
