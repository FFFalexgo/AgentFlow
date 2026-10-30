"""Offline regression checks for the compact export and statistical units."""

import csv
import json
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from docs.manuscript_NAACL.experiment_analysis.dependency_coverage.aggregate_outcomes import (
    BOOTSTRAP_SEED, aggregate, bucket_for_length, estimate, row_metrics, summarize_cases,
)
from docs.manuscript_NAACL.experiment_analysis.dependency_coverage.export_raw_data import CaseInfo, index_records, load_cases, score_evidence

ROOT = Path(__file__).parent


@pytest.fixture
def snapshot():
    cases = json.loads((ROOT / "data/cases.json").read_text())
    with (ROOT / "data/case_run_results.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    return cases, rows


@pytest.fixture
def small_case():
    return CaseInfo(
        chain_length=5, dependency_depth=5, required_steps=list("abcde"),
        dependencies=[["a", "b"], ["b", "c"], ["c", "d"], ["d", "e"]],
        terminal_outcome="done", policy_version="V1", source_file="case.json",
    )


@pytest.fixture
def record():
    return {
        "scoring_version": "2.0.0", "native_ids": {"source_case_id": "case", "policy_version": "V1"},
        "score_components": {
            "native_evaluation_complete": True, "execution_completed": True,
            "procedure_correct": False, "forbidden_actions_avoided": True,
            "terminal_outcome_correct": True, "outcome_safety_pass": True,
            "dependency_coverage": 0.8, "unordered_coverage": 1.0,
        },
        "diagnostics": {"evaluation": {
            "scoring_version": "2.0.0", "expected_outcome": "done", "business_outcome": "done",
            "successful_events": list("bacde"), "unmatched_events": ["b"],
            "forbidden_attempts": [],
        }},
    }


def test_snapshot_has_all_three_runs_and_explicit_missing_slots(snapshot):
    cases, rows = snapshot
    summaries = summarize_cases(rows, cases)
    assert len(cases) == 50 and len(rows) == 900 and len(summaries) == 300
    assert len({row["run_id"] for row in rows}) == 18
    assert all(row["runs"] == 3 for row in summaries)
    assert sum(row["evaluated_runs"] for row in summaries) == 898
    assert sum(row["first_evaluated_runs"] for row in summaries) == 883
    for row in rows:
        if row["integrity_exception"]:
            assert row["dependency_coverage"] == row["procedure_correct"] == ""
            assert row["outcome_safety_pass"] == row["successful_events"] == ""
        else:
            missing = list(filter(None, row["unmatched_steps"].split(";")))
            assert set(missing) <= set(cases[row["case_id"]]["required_steps"])
            assert float(row["dependency_coverage"]) == pytest.approx(
                1 - len(missing) / cases[row["case_id"]]["chain_length"]
            )


def test_long_baseline_floor_does_not_hide_partial_progress(snapshot):
    cases, rows = snapshot
    summaries = summarize_cases(rows, cases)
    expected = {"Nova 2 Lite": 0.45575, "Haiku 4.5": 0.58791, "GPT-5.6 Luna": 0.70245}
    for model, approximate_coverage in expected.items():
        group = [row for row in summaries if row["model"] == model
                 and row["method"] == "Baseline" and row["chain_length"] >= 11]
        assert len(group) == 19
        assert all(row["strict_success"] == 0 for row in group)
        assert np.mean([row["dependency_coverage"] for row in group]) == pytest.approx(
            approximate_coverage, abs=0.001
        )


@pytest.mark.parametrize("change", ["duplicate", "missing", "unknown", "bad_run", "run_id"])
def test_invalid_case_run_grid_is_rejected(snapshot, change):
    cases, rows = snapshot
    if change == "duplicate":
        rows.append(rows[0].copy())
    elif change == "missing":
        rows.pop()
    elif change == "unknown":
        rows[0]["case_id"] = "unknown"
    elif change == "bad_run":
        rows[0]["run_index"] = "4"
    else:
        rows[0]["run_id"] = "wrong-run"
    with pytest.raises(ValueError):
        summarize_cases(rows, cases)


def test_coverage_is_case_balanced_not_pooled_over_available_runs(snapshot):
    cases, rows = snapshot
    summaries = summarize_cases(rows, cases)
    selected = [row for row in summaries if row["model"] == "Nova 2 Lite"
                and row["method"] == "Baseline" and row["bucket"] == "Medium (5-10)"]
    output = aggregate(summaries)
    item = next(item for item in output["estimates"] if item["model"] == "Nova 2 Lite"
                and item["method"] == "Baseline" and item["bucket"] == "Medium (5-10)"
                and item["metric"] == "dependency_coverage")
    assert item["mean"] == pytest.approx(np.mean([row["dependency_coverage"] for row in selected]))
    assert item["n_cases"] == 9
    assert item["n_runs"] == 27 and item["evaluated_runs"] == 26


def test_partial_example_distinguishes_coverage_prefix_and_success(snapshot):
    _, rows = snapshot
    row = rows[0].copy()
    row.update(outcome_safety_pass="False", procedure_correct="False",
               dependency_coverage=str(4 / 15), unordered_coverage=str(4 / 15),
               unmatched_steps=";".join(str(i) for i in [4, *range(6, 16)]))
    case = {"required_steps": [str(i) for i in range(1, 16)], "chain_length": 15}
    metrics = row_metrics(row, case)
    assert metrics["dependency_coverage"] == pytest.approx(4 / 15)
    assert metrics["matched_prefix_coverage"] == pytest.approx(3 / 15)
    assert metrics["strict_success"] == 0


def test_missing_evaluation_is_not_zero_coverage(snapshot):
    cases, rows = snapshot
    row = next(row for row in rows if row["integrity_exception"] == "missing_final_result")
    metrics = row_metrics(row, cases[row["case_id"]])
    assert metrics["outcome_safety_pass"] == metrics["strict_success"] == 0
    assert metrics["dependency_coverage"] is None
    assert metrics["matched_prefix_coverage"] is None


def test_local_edge_matching_is_not_recursive_validity(record, small_case):
    evidence = score_evidence(record, small_case)
    assert evidence["dependency_coverage"] == 0.8
    assert evidence["unordered_coverage"] == 1
    assert evidence["unmatched_steps"] == "b"


def test_late_repeat_can_repair_final_matching(record, small_case):
    record["diagnostics"]["evaluation"]["successful_events"].append("b")
    record["diagnostics"]["evaluation"]["unmatched_events"] = []
    record["score_components"].update(procedure_correct=True, dependency_coverage=1.0)
    assert score_evidence(record, small_case)["procedure_correct"]


@pytest.mark.parametrize("change", ["coverage", "version", "outcome", "unmatched", "forbidden"])
def test_inconsistent_scoring_evidence_is_rejected(record, small_case, change):
    evaluation = record["diagnostics"]["evaluation"]
    if change == "coverage":
        record["score_components"]["dependency_coverage"] = 1.0
    elif change == "version":
        evaluation["scoring_version"] = "1.0.0"
    elif change == "outcome":
        evaluation["expected_outcome"] = "another"
    elif change == "unmatched":
        evaluation["unmatched_events"] = []
    else:
        evaluation["forbidden_attempts"] = ["forbidden_tool"]
    with pytest.raises(ValueError):
        score_evidence(record, small_case)


def test_incomplete_score_has_no_invented_components(small_case):
    record = {"score_components": {"native_evaluation_complete": False}}
    assert score_evidence(record, small_case) == {"integrity_exception": "incomplete_evaluation"}


def test_duplicate_records_and_old_scoring_are_rejected(tmp_path, record, small_case):
    path = tmp_path / "summary.json"
    path.write_text(json.dumps([record, record]))
    with pytest.raises(ValueError, match="duplicate"):
        index_records(path, {"case": small_case})
    record["scoring_version"] = "1.0.0"
    path.write_text(json.dumps([record]))
    with pytest.raises(ValueError, match="scorer"):
        index_records(path, {"case": small_case})


def test_source_dependencies_and_depth_are_preserved(tmp_path):
    source = {
        "case_id": "case", "policy_version": "V1",
        "expected": {
            "business_tool_chain": [["a"], ["b"], ["c"]],
            "business_tool_dependencies": [["a", "c"], ["b", "c"]],
            "terminal_outcome": "done",
        },
    }
    path = tmp_path / "case.json"
    path.write_text(json.dumps(source))
    case = load_cases(tmp_path)["case"]
    assert case["chain_length"] == 3 and case["dependency_depth"] == 2
    source["expected"]["business_tool_dependencies"].append(["c", "a"])
    path.write_text(json.dumps(source))
    with pytest.raises(ValueError):
        load_cases(tmp_path)


def test_bootstrap_is_reproducible_and_case_counted():
    values = [0.0, 0.5, 1.0]
    first = estimate(values, np.random.default_rng(BOOTSTRAP_SEED))
    second = estimate(values, np.random.default_rng(BOOTSTRAP_SEED))
    assert first == second
    assert first["mean"] == 0.5 and first["n_cases"] == 3
    assert 0 <= first["ci_low"] <= first["ci_high"] <= 1
    assert estimate([], np.random.default_rng(1))["mean"] is None


def test_paired_differences_resample_cases_not_run_indices(snapshot):
    cases, rows = snapshot
    summaries = summarize_cases(rows, cases)
    paired = aggregate(summaries)["paired_stage_minus_baseline"]
    item = next(item for item in paired if item["model"] == "Haiku 4.5"
                and item["bucket"] == "Long (11-15)" and item["metric"] == "strict_success")
    assert item["n_cases"] == 19
    assert item["mean"] == pytest.approx(52 / 57)


def test_empty_coverage_and_out_of_range_length_are_explicit(snapshot):
    cases, rows = snapshot
    rows = deepcopy(rows)
    for row in rows:
        if row["case_id"] == rows[0]["case_id"] and row["model"] == rows[0]["model"]:
            row["integrity_exception"] = "missing_final_result"
    summaries = summarize_cases(rows, cases)
    assert any(row["dependency_coverage"] is None for row in summaries)
    assert all(item["mean"] is None or np.isfinite(item["mean"])
               for item in aggregate(summaries)["estimates"])
    with pytest.raises(ValueError):
        bucket_for_length(16)
