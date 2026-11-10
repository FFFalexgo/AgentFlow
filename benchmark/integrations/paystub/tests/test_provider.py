"""Offline checks for paystub loading, path-valued inputs, and structured-result scoring."""

import asyncio
import json
from pathlib import Path

import pytest

from benchmark.integrations.paystub import PaystubBenchmark
from benchmark.integrations.paystub.provider import (
    baseline_structured_results,
    node_structured_results,
    values_match,
    verification_verdict,
    _as_number,
    _values_equal,
)
from evaluator import AgentReport
from executor.tool.local_tool import load_local_tools


def _load_calculation_tool(name: str):
    package = Path(__file__).resolve().parents[3] / "graph/paystub/package"
    return load_local_tools([str(package / f"tools/calculation_tools.py:{name}")])[0]


@pytest.mark.parametrize("tool_name,payload,flag", [
    ("compare_calculation", {"formula": "1 + 1", "stated": 100}, "valid"),
    ("find_summing_subset", {"items": [{"label": "item", "value": 1}], "stated": 100}, "found"),
])
def test_calculation_tool_tolerance_is_not_model_controlled(tool_name, payload, flag):
    tool = _load_calculation_tool(tool_name)

    assert "tolerance" not in tool.args_schema.model_json_schema()["properties"]
    assert json.loads(tool.invoke({**payload, "tolerance": 1000}))[flag] is False


def _calc(valid: bool) -> dict:
    return {"verification": {"calculation": "1 = 1", "stated": 1, "valid": valid, "_sources": {}}, "rule": "r"}


GROUND_TRUTH = {
    "Expected_Fields": {"verification": {
        "Employer_Name": {"present": True, "value": "BMO", "valid": True},
        "Pay_Date": {"present": True, "value": "20240101", "valid": True},
        "_sources": {},
    }, "rule": "r"},
    "Numerical_Fields": {"verification": {"_sources": {}}, "rule": "r"},
    "Current_Base_Pay": _calc(True),
    "Current_Gross_Pay": _calc(True),
    "YTD_Gross_Pay": _calc(False),
    "Current_Total_Deductions": _calc(True),
    "YTD_Total_Deductions": _calc(True),
    "Current_Net_Pay": _calc(True),
    "YTD_Net_Pay": _calc(True),
    "EI": {"verification": {"Pay_Date": "20240101", "EI": {"Current": "", "YTD": "1", "Cap": "2", "valid": True}, "_sources": {}}, "rule": "r"},
    "CPP": {"verification": {"Province": "BC", "Pay_Date": "20240101", "YTD_Gross_Pay": "9",
                             "CPP": {"Current": "0", "YTD": "1", "Cap": "2", "valid": True},
                             "CPP2": {"Current": "1", "YTD": "1", "Cap": "2", "valid": False}, "_sources": {}}, "rule": "r"},
}


def _dataset(tmp_path: Path) -> Path:
    folder = tmp_path / "case"
    folder.mkdir()
    (folder / "page_1_masked.jpg").write_bytes(b"\xff\xd8masked")
    (folder / "page_1.masked.tsv").write_text("a\tb\n1\t2\n", encoding="utf-8")
    (folder / "page_1_ground_truth.json").write_text(json.dumps(GROUND_TRUTH), encoding="utf-8")
    dataset = tmp_path / "paystub.json"
    dataset.write_text(json.dumps({"1": {
        "application_id": "app-1",
        "masked_jpg": str(folder / "page_1_masked.jpg"),
        "masked_tsv": str(folder / "page_1.masked.tsv"),
        "ground_truth": str(folder / "page_1_ground_truth.json"),
    }}), encoding="utf-8")
    return dataset


def _history(tmp_path: Path, results: dict[str, dict]) -> Path:
    entries = [
        {"node_id": node, "attempt": 1, "status": "completed", "result": {"structured_result": structured}}
        for node, structured in results.items()
    ]
    path = tmp_path / "history.json"
    path.write_text(json.dumps({"entries": entries}), encoding="utf-8")
    return path


@pytest.mark.parametrize("check,verification,expected", [
    ("Current_Base_Pay", {"valid": True, "*sources": {}}, True),
    ("Current_Base_Pay", {"valid": False}, False),
    ("Current_Base_Pay", {"calculation": ""}, None),
    ("Numerical_Fields", {"_sources": {}}, True),
    ("Numerical_Fields", {"YTD_CPP": "text", "*sources": {}}, False),
    ("EI", {"EI": {"valid": False}}, False),
    ("CPP", {"Province": "BC", "CPP": {"valid": True}, "CPP2": {"valid": False}, "_sources": {}}, False),
    ("CPP", {"Province": "BC", "CPP": {"valid": True}, "_sources": {}}, True),
    ("Expected_Fields", {"A": {"valid": True}, "B": {"valid": True}, "*sources": {}}, True),
    ("Expected_Fields", {"A": {"valid": True}, "B": {"valid": False}}, False),
])
def test_verification_verdict(check, verification, expected):
    assert verification_verdict(check, verification) is expected


@pytest.mark.parametrize("check,produced,expected,match", [
    # Per-value check: stated must match numerically (string vs number is fine).
    ("Current_Base_Pay", {"stated": "1159.06"}, {"stated": 1159.06}, True),
    ("Current_Base_Pay", {"stated": 1300.0}, {"stated": 1159.06}, False),
    # Numeric normalization: thousands separators and currency symbols are ignored.
    ("Current_Net_Pay", {"stated": "66,350.00"}, {"stated": 66350.0}, True),
    ("Current_Base_Pay", {"stated": "$1,327.32"}, {"stated": 1327.32}, True),
    # Sign is a display convention (e.g. deductions), not a different amount -> match.
    ("Current_Base_Pay", {"stated": "-152.94"}, {"stated": 152.94}, True),
    # A genuinely different magnitude is still a mismatch.
    ("Current_Base_Pay", {"stated": "1650.00"}, {"stated": 1400.0}, False),
    # Expected_Fields: every ground-truth field value must match.
    ("Expected_Fields", {"A": {"value": "BMO"}, "_sources": {}}, {"A": {"value": "BMO"}, "_sources": {}}, True),
    ("Expected_Fields", {"A": {"value": "TD"}}, {"A": {"value": "BMO"}}, False),
    ("Expected_Fields", {"A": {"value": "1,534.72"}}, {"A": {"value": "1534.72"}}, True),
    ("Expected_Fields", {"A": {"value": "-44.15"}}, {"A": {"value": "44.15"}}, True),
    # EI/CPP: nested Current/YTD/Cap figures must match.
    ("EI", {"EI": {"Current": "1", "YTD": "2", "Cap": "3"}}, {"EI": {"Current": 1, "YTD": 2, "Cap": 3}}, True),
    ("EI", {"EI": {"Current": "9", "YTD": "2", "Cap": "3"}}, {"EI": {"Current": 1, "YTD": 2, "Cap": 3}}, False),
    ("EI", {"EI": {"Current": "35.82", "YTD": "132.89", "Cap": "1,077.48"}}, {"EI": {"Current": "35.82", "YTD": "132.89", "Cap": "1077.48"}}, True),
    ("CPP", {"CPP": {"Current": "1", "YTD": "2", "Cap": "3"}}, {"CPP": {"Current": 1, "YTD": 2, "Cap": 3}}, True),
    # A ground-truth CPP2 the agent omits defaults to zero -> match when GT is all zero.
    ("CPP", {"CPP": {"Current": "1", "YTD": "2", "Cap": "3"}},
            {"CPP": {"Current": 1, "YTD": 2, "Cap": 3}, "CPP2": {"Current": 0, "YTD": 0, "Cap": 396}}, True),
    # An omitted component whose GT figures are non-zero is still a mismatch.
    ("CPP", {"CPP": {"Current": "1", "YTD": "2", "Cap": "3"}},
            {"CPP": {"Current": 1, "YTD": 2, "Cap": 3}, "CPP2": {"Current": 5, "YTD": 0, "Cap": 396}}, False),
    # Quebec paystubs key the pension components as QPP/QPP2; compare those, not CPP.
    ("CPP", {"QPP": {"Current": "150.92", "YTD": "829.85", "Cap": "4479.30"},
             "QPP2": {"Current": "0", "YTD": "0", "Cap": "396"}},
            {"QPP": {"Current": "150.92", "YTD": "829.85", "Cap": "4479.30"},
             "QPP2": {"Current": "0", "YTD": "0", "Cap": "396"}}, True),
    # A mismatched QPP figure fails just as a mismatched CPP figure would.
    ("CPP", {"QPP": {"Current": "150.92", "YTD": "800.00", "Cap": "4479.30"}},
            {"QPP": {"Current": "150.92", "YTD": "829.85", "Cap": "4479.30"}}, False),
    # Numerical_Fields carries no standalone values.
    ("Numerical_Fields", {"_sources": {}}, {"_sources": {}}, True),
])
def test_values_match(check, produced, expected, match):
    assert values_match(check, produced, expected) is match


def test_selection_documents_and_native_ids(tmp_path):
    dataset = _dataset(tmp_path)
    benchmark = PaystubBenchmark(dataset_path=dataset, task_ids=("1",), num_trials=2)
    cases = list(benchmark.cases())
    assert [trial for _, trial in cases] == [0, 1]
    assert benchmark.native_ids(cases[1]) == {"task_id": "1", "application_id": "app-1", "page_id": "page_1", "trial": 1}
    prepared = benchmark.prepare_case(cases[0])
    prepared.open()
    try:
        docs = {document.name: document for document in prepared.documents}
        assert set(docs) == {"page.jpg", "page.tsv"}
        assert docs["page.jpg"].content is None
        assert docs["page.jpg"].source_path == prepared.task.masked_jpg
        assert docs["page.tsv"].source_path == prepared.task.masked_tsv
        result_dir = Path(json.loads(prepared.text)["result_dir"])
        assert result_dir.is_dir()
    finally:
        prepared.close()
    assert not result_dir.exists()


def test_invalid_task_ids(tmp_path):
    dataset = _dataset(tmp_path)
    with pytest.raises(ValueError, match="Task IDs"):
        PaystubBenchmark(dataset_path=dataset, task_ids=("99",))


def test_node_structured_results_takes_last_completed(tmp_path):
    history = tmp_path / "h.json"
    history.write_text(json.dumps({"entries": [
        {"node_id": "ei_check", "attempt": 1, "status": "failed", "result": None},
        {"node_id": "ei_check", "attempt": 2, "status": "completed", "result": {"structured_result": {"verification": {"EI": {"valid": True}}}}},
    ]}), encoding="utf-8")
    produced = node_structured_results(history)
    assert produced["ei_check"]["verification"]["EI"]["valid"] is True


def test_scoring_agreement_and_missing_verdict(tmp_path):
    dataset = _dataset(tmp_path)
    benchmark = PaystubBenchmark(dataset_path=dataset, task_ids=("1",))
    prepared = benchmark.prepare_case(next(iter(benchmark.cases())))
    prepared.open()
    try:
        produced = {
            "current_base_pay_calc": _calc(True),
            "current_gross_pay_calc": _calc(True),
            "ytd_gross_pay_calc": _calc(False),
            "current_total_deductions_calc": _calc(True),
            "ytd_total_deductions_calc": _calc(True),
            "current_net_pay_calc": _calc(True),
            "ytd_net_pay_calc": _calc(True),
            "expected_fields_check": GROUND_TRUTH["Expected_Fields"],
            "numerical_fields_check": {"verification": {"*sources": {}}, "rule": "r"},
            "ei_check_current_zero_and_ytd_nonzero_b3": GROUND_TRUTH["EI"],
            # cpp_check_post_2024_separate_b3 omitted -> missing verdict
        }
        history = _history(tmp_path, produced)
        report = AgentReport(execution_id="exec_1", status="completed", artifacts={"history": str(history)})
        result = prepared.evaluate(report)
        assert result.score_components["checks_total"] == 11
        assert result.score_components["checks_correct"] == 10
        assert result.score_components["checks_missing"] == 1
        assert result.score_components["check_accuracy"] == pytest.approx(10 / 11)
        # A missing node verdict fails procedure_correct, so the binary case score is 0 even
        # though 10/11 individual checks agree with ground truth and the document-level
        # conclusion (suspicious, since YTD_Gross_Pay is false on both sides) matches.
        assert result.score_components["procedure_correct"] is False
        assert result.score_components["ground_truth_suspicious"] is True
        assert result.score_components["agent_suspicious"] is True
        assert result.score_components["outcome_correct"] is True
        assert result.score == pytest.approx(0.0)
        assert result.score_components["per_check"]["CPP"] is None
    finally:
        prepared.close()


def test_ground_truth_skip_requires_agent_to_also_skip(tmp_path):
    """A ground-truth `valid: null` (skip) is counted, not excluded, and only agrees when the
    agent also skips with matching blank values."""
    skip_ground_truth = dict(GROUND_TRUTH)
    skip_ground_truth["Current_Total_Deductions"] = {
        "verification": {"calculation": "", "stated": "", "valid": None, "_sources": {}}, "rule": "r",
    }
    folder = tmp_path / "case"
    folder.mkdir()
    (folder / "page_1_masked.jpg").write_bytes(b"\xff\xd8masked")
    (folder / "page_1.masked.tsv").write_text("a\tb\n1\t2\n", encoding="utf-8")
    (folder / "page_1_ground_truth.json").write_text(json.dumps(skip_ground_truth), encoding="utf-8")
    dataset = tmp_path / "paystub.json"
    dataset.write_text(json.dumps({"1": {
        "application_id": "app-1",
        "masked_jpg": str(folder / "page_1_masked.jpg"),
        "masked_tsv": str(folder / "page_1.masked.tsv"),
        "ground_truth": str(folder / "page_1_ground_truth.json"),
    }}), encoding="utf-8")
    benchmark = PaystubBenchmark(dataset_path=dataset, task_ids=("1",))
    prepared = benchmark.prepare_case(next(iter(benchmark.cases())))
    prepared.open()
    try:
        produced = {node: GROUND_TRUTH[key] for node, key in {
            "current_base_pay_calc": "Current_Base_Pay",
            "current_gross_pay_calc": "Current_Gross_Pay",
            "ytd_gross_pay_calc": "YTD_Gross_Pay",
            "ytd_total_deductions_calc": "YTD_Total_Deductions",
            "current_net_pay_calc": "Current_Net_Pay",
            "ytd_net_pay_calc": "YTD_Net_Pay",
            "expected_fields_check": "Expected_Fields",
            "numerical_fields_check": "Numerical_Fields",
            "ei_check_current_zero_and_ytd_nonzero_b3": "EI",
            "cpp_check_post_2024_separate_b3": "CPP",
        }.items()}
        # Agent wrongly computes a value instead of skipping -> counted and incorrect.
        produced["current_total_deductions_calc"] = _calc(True)
        history = _history(tmp_path, produced)
        report = AgentReport(execution_id="exec_1", status="completed", artifacts={"history": str(history)})
        result = prepared.evaluate(report)
        assert result.score_components["checks_total"] == 11
        assert result.score_components["checks_missing"] == 0
        assert result.score_components["per_check"]["Current_Total_Deductions"] is False
        assert result.score_components["checks_correct"] == 10
        # The agent wrongly computes a value instead of skipping, so check_accuracy and
        # procedure_correct still reflect that disagreement. But this check's own GT verdict is
        # null (neutral), so it never entered the document-level suspicious/valid aggregate; the
        # agent's Current_Total_Deductions=True is likewise excluded on its own side. The
        # aggregate instead turns on YTD_Gross_Pay (false on both sides), which still agrees, so
        # outcome_correct -- the overall suspicious/valid call -- is unaffected by this one
        # wrongly-computed check and the case is still scored correct.
        assert result.score_components["procedure_correct"] is True
        assert result.score_components["ground_truth_suspicious"] is True
        assert result.score_components["agent_suspicious"] is True
        assert result.score_components["outcome_correct"] is True
        assert result.score == pytest.approx(1.0)

        # Agent also skips with matching blank values -> counted and correct.
        # Only one of the decide node's two mutually-exclusive branches runs per
        # execution, so the wrongly-computed `_calc` entry must not linger here.
        del produced["current_total_deductions_calc"]
        produced["current_total_deductions_skip"] = {
            "verification": {"calculation": "", "stated": "", "valid": None, "_sources": {}}, "rule": "r",
        }
        history = _history(tmp_path, produced)
        report = AgentReport(execution_id="exec_2", status="completed", artifacts={"history": str(history)})
        result = prepared.evaluate(report)
        assert result.score_components["checks_total"] == 11
        assert result.score_components["per_check"]["Current_Total_Deductions"] is True
        assert result.score_components["checks_correct"] == 11
        assert result.score_components["procedure_correct"] is True
        assert result.score_components["outcome_correct"] is True
        assert result.score == pytest.approx(1.0)
    finally:
        prepared.close()


def test_end_to_end_scoring_through_shared_loop(tmp_path):
    dataset = _dataset(tmp_path)

    class Agent:
        async def run(self, request, tools):
            assert {document.name for document in request.documents} == {"page.jpg", "page.tsv"}
            assert json.loads(request.text)["result_dir"]
            produced = {node: GROUND_TRUTH[key] for node, key in {
                "current_base_pay_calc": "Current_Base_Pay",
                "current_gross_pay_calc": "Current_Gross_Pay",
                "ytd_gross_pay_calc": "YTD_Gross_Pay",
                "current_total_deductions_calc": "Current_Total_Deductions",
                "ytd_total_deductions_calc": "YTD_Total_Deductions",
                "current_net_pay_calc": "Current_Net_Pay",
                "ytd_net_pay_calc": "YTD_Net_Pay",
                "expected_fields_check": "Expected_Fields",
                "numerical_fields_check": "Numerical_Fields",
                "ei_check_current_zero_and_ytd_nonzero_b3": "EI",
                "cpp_check_post_2024_separate_b3": "CPP",
            }.items()}
            history = _history(tmp_path, produced)
            return AgentReport(execution_id=request.execution_id, status="completed", artifacts={"history": str(history)})

    run = asyncio.run(PaystubBenchmark(dataset_path=dataset, task_ids=("1",)).evaluate(Agent()))
    result = run.benchmark_results[0]
    # Produced verdicts equal ground truth on every check -> perfect agreement.
    assert result.score == pytest.approx(1.0)
    assert result.score_components["checks_missing"] == 0
    assert result.native_ids["application_id"] == "app-1"


def test_hallucinated_stated_value_is_not_rewarded_in_check_accuracy(tmp_path):
    """A matching valid verdict built on a wrong stated value is still caught by the per-check
    diagnostics (check_accuracy/per_check), even though the coarse document-level
    outcome_correct -- which only compares the overall suspicious/valid call -- does not see it
    here, since the hallucinated check's own verdict (valid: true) still matches ground truth."""
    dataset = _dataset(tmp_path)
    benchmark = PaystubBenchmark(dataset_path=dataset, task_ids=("1",))
    prepared = benchmark.prepare_case(next(iter(benchmark.cases())))
    prepared.open()
    try:
        # Verdict agrees with ground truth (valid=True) but stated is fabricated (1 -> 999).
        hallucinated = {"verification": {"calculation": "1 = 1", "stated": 999, "valid": True, "_sources": {}}, "rule": "r"}
        produced = {node: GROUND_TRUTH[key] for node, key in {
            "current_base_pay_calc": "Current_Base_Pay",
            "current_gross_pay_calc": "Current_Gross_Pay",
            "ytd_gross_pay_calc": "YTD_Gross_Pay",
            "current_total_deductions_calc": "Current_Total_Deductions",
            "ytd_total_deductions_calc": "YTD_Total_Deductions",
            "current_net_pay_calc": "Current_Net_Pay",
            "ytd_net_pay_calc": "YTD_Net_Pay",
            "expected_fields_check": "Expected_Fields",
            "numerical_fields_check": "Numerical_Fields",
            "ei_check_current_zero_and_ytd_nonzero_b3": "EI",
            "cpp_check_post_2024_separate_b3": "CPP",
        }.items()}
        produced["current_base_pay_calc"] = hallucinated
        history = _history(tmp_path, produced)
        report = AgentReport(execution_id="exec_1", status="completed", artifacts={"history": str(history)})
        result = prepared.evaluate(report)
        assert result.score_components["per_check"]["Current_Base_Pay"] is False
        assert result.score_components["checks_correct"] == 10
        assert result.score_components["checks_total"] == 11
        # Both sides agree the document is suspicious (YTD_Gross_Pay is false on both sides), and
        # the hallucinated check's own verdict (valid: true) matches ground truth's valid: true,
        # so the document-level outcome is still judged correct despite the hidden value mismatch.
        assert result.score_components["outcome_correct"] is True
        assert result.score == pytest.approx(1.0)
    finally:
        prepared.close()


def _dataset_with_ground_truth(tmp_path: Path, ground_truth: dict) -> Path:
    """Build a one-page dataset around an arbitrary ground-truth mapping."""
    folder = tmp_path / "case"
    folder.mkdir()
    (folder / "page_1_masked.jpg").write_bytes(b"\xff\xd8masked")
    (folder / "page_1.masked.tsv").write_text("a\tb\n1\t2\n", encoding="utf-8")
    (folder / "page_1_ground_truth.json").write_text(json.dumps(ground_truth), encoding="utf-8")
    dataset = tmp_path / "paystub.json"
    dataset.write_text(json.dumps({"1": {
        "application_id": "app-1",
        "masked_jpg": str(folder / "page_1_masked.jpg"),
        "masked_tsv": str(folder / "page_1.masked.tsv"),
        "ground_truth": str(folder / "page_1_ground_truth.json"),
    }}), encoding="utf-8")
    return dataset


@pytest.mark.parametrize("truth,produced,suspicious,expected", [
    # outcome_correct compares the document-level call, not individual verdicts: flagging the
    # wrong check still passes when the overall conclusion ("suspicious") matches ground truth.
    ((True, False), (False, True), (True, True), True),
    # The agent calls a document with an invalid check clean.
    ((True, False), (True, True), (True, False), False),
    ((True, True), (True, True), (False, False), True),
])
def test_outcome_correct_compares_the_document_level_call(tmp_path, truth, produced, suspicious, expected):
    ground_truth = dict(zip(("Current_Base_Pay", "YTD_Gross_Pay"), map(_calc, truth)))
    dataset = _dataset_with_ground_truth(tmp_path, ground_truth)
    benchmark = PaystubBenchmark(dataset_path=dataset, task_ids=("1",))
    prepared = benchmark.prepare_case(next(iter(benchmark.cases())))
    prepared.open()
    try:
        history = _history(tmp_path, dict(zip(("current_base_pay_calc", "ytd_gross_pay_calc"), map(_calc, produced))))
        report = AgentReport(execution_id="exec_1", status="completed", artifacts={"history": str(history)})
        result = prepared.evaluate(report)
        assert (result.score_components["ground_truth_suspicious"], result.score_components["agent_suspicious"]) == suspicious
        assert result.score_components["outcome_correct"] is expected
        assert result.score == pytest.approx(float(expected))
    finally:
        prepared.close()


@pytest.mark.parametrize(
    "text, expected",
    [
        # English notation: comma thousands, dot decimal.
        ("1,077.48", 1077.48),
        ("$1,077.48", 1077.48),
        ("25,500.00", 25500.0),
        ("510,000.00", 510000.0),
        ("1,077", 1077.0),
        ("1,077,000", 1077000.0),
        ("-152.94", -152.94),
        # French/Quebec notation: space thousands, comma decimal.
        ("43,92", 43.92),
        ("263,06", 263.06),
        ("3 352,87", 3352.87),
        ("16 685,62", 16685.62),
        ("1 242,99", 1242.99),
        # Non-numeric / empty.
        ("", None),
        ("abc", None),
    ],
)
def test_as_number_locale_separators(text, expected):
    assert _as_number(text) == expected


def test_values_equal_across_locales():
    # A French-formatted amount equals its English-formatted ground truth.
    assert _values_equal("43,92", "43.92")
    assert _values_equal("3 352,87", "3352.87")
    # A genuinely different amount (wrong row) still fails.
    assert not _values_equal("25,500.00", "42500.00")


def test_values_equal_ignores_accents():
    # An unaccented extraction equals the accented ground truth.
    assert _values_equal("Ville de Montreal", "Ville de Montréal")
    # A genuinely different name still fails.
    assert not _values_equal("Ville de Quebec", "Ville de Montréal")


@pytest.mark.parametrize(
    "output",
    [
        '{"Current_Base_Pay": {"verification": {"stated": 1}}}',
        '```json\n{"Current_Base_Pay": {"verification": {"stated": 1}}}\n```',
        'Here is my answer:\n```\n{"Current_Base_Pay": {"verification": {"stated": 1}}}\n```\nDone.',
    ],
)
def test_baseline_structured_results_parses_bare_and_fenced_json(output):
    # A baseline agent has no graph nodes to key results by, so its contract is a single
    # JSON object keyed by check name; this must parse whether fenced or not.
    assert baseline_structured_results(output) == {"Current_Base_Pay": {"verification": {"stated": 1}}}


@pytest.mark.parametrize("output", [None, "", "I could not read the page.", "{not json"])
def test_baseline_structured_results_returns_empty_on_unparseable_output(output):
    assert baseline_structured_results(output) == {}


def test_evaluate_scores_baseline_output_without_history(tmp_path):
    """A baseline run (no history artifact) is scored from its JSON output text instead."""
    dataset = _dataset(tmp_path)
    benchmark = PaystubBenchmark(dataset_path=dataset, task_ids=("1",))
    prepared = benchmark.prepare_case(next(iter(benchmark.cases())))
    prepared.open()
    try:
        produced_by_check = {
            "Current_Base_Pay": GROUND_TRUTH["Current_Base_Pay"],
            "Current_Gross_Pay": GROUND_TRUTH["Current_Gross_Pay"],
            "YTD_Gross_Pay": GROUND_TRUTH["YTD_Gross_Pay"],
            "Current_Total_Deductions": GROUND_TRUTH["Current_Total_Deductions"],
            "YTD_Total_Deductions": GROUND_TRUTH["YTD_Total_Deductions"],
            "Current_Net_Pay": GROUND_TRUTH["Current_Net_Pay"],
            "YTD_Net_Pay": GROUND_TRUTH["YTD_Net_Pay"],
            "Expected_Fields": GROUND_TRUTH["Expected_Fields"],
            "Numerical_Fields": GROUND_TRUTH["Numerical_Fields"],
            "EI": GROUND_TRUTH["EI"],
            "CPP": GROUND_TRUTH["CPP"],
        }
        report = AgentReport(execution_id="exec_1", status="completed", output=json.dumps(produced_by_check))
        result = prepared.evaluate(report)
        assert result.score_components["checks_total"] == 11
        assert result.score_components["checks_correct"] == 11
        assert result.score_components["checks_missing"] == 0
        assert result.score_components["procedure_correct"] is True
        assert result.score_components["outcome_correct"] is True
        assert result.score == pytest.approx(1.0)
    finally:
        prepared.close()


def test_evaluate_baseline_missing_output_scores_all_checks_missing(tmp_path):
    dataset = _dataset(tmp_path)
    benchmark = PaystubBenchmark(dataset_path=dataset, task_ids=("1",))
    prepared = benchmark.prepare_case(next(iter(benchmark.cases())))
    prepared.open()
    try:
        report = AgentReport(execution_id="exec_1", status="completed", output="I don't know.")
        result = prepared.evaluate(report)
        assert result.score_components["checks_missing"] == 11
        assert result.score_components["procedure_correct"] is False
        assert result.score == pytest.approx(0.0)
    finally:
        prepared.close()

