"""Paystub integration for the paystub_standard graph.

Each case is one paystub page. Only masked evidence is supplied: the masked JPG is
the page image the pre-run hook processes (Textract + knowledge extraction) and the
masked ``.tsv`` is its OCR. The origin image is never sent to the graph. Documents
are supplied as filesystem paths so the hook can read them via ``source_path``.
Ground truth is retained here for scoring and never enters the request.
"""

import json
import shutil
import tempfile
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from evaluator import (
    AgentReport,
    Benchmark,
    BenchmarkResult,
    PreparedCase,
    RequestDocumentSpec,
)
from provider import ModelSelection, ProviderSession

DATASET_ROOT = Path(__file__).resolve().parents[2] / "dataset/paystub"
DEFAULT_DATASET = DATASET_ROOT / "paystubs.json"

_SOURCES_KEYS = {"_sources", "*sources"}
_CPP_META_KEYS = {"Province", "Pay_Date", "YTD_Gross_Pay"} | _SOURCES_KEYS
_REQUIRED_FIELDS = ("application_id", "masked_jpg", "masked_tsv", "ground_truth")


@dataclass(frozen=True)
class PaystubTask:
    """One paystub page: the masked page image, its OCR, and its ground truth."""

    task_id: str
    application_id: str
    page_id: str
    masked_jpg: Path
    masked_tsv: Path
    ground_truth: Path


def load_tasks(dataset_path: Path) -> dict[str, PaystubTask]:
    """Load and validate the paystub dataset, keyed by source task ID."""
    records = json.loads(Path(dataset_path).read_text(encoding="utf-8"))
    if not isinstance(records, dict) or not records:
        raise ValueError("Paystub dataset must be a non-empty object keyed by task ID.")
    tasks: dict[str, PaystubTask] = {}
    for task_id, record in records.items():
        missing = [field for field in _REQUIRED_FIELDS if not record.get(field)]
        if missing:
            raise ValueError(f"Task {task_id} is missing required fields: {', '.join(missing)}.")
        masked_jpg = Path(record["masked_jpg"])
        tasks[task_id] = PaystubTask(
            task_id=task_id,
            application_id=str(record["application_id"]),
            page_id=masked_jpg.name.removesuffix("_masked.jpg"),
            masked_jpg=masked_jpg,
            masked_tsv=Path(record["masked_tsv"]),
            ground_truth=Path(record["ground_truth"]),
        )
    return tasks


def verification_verdict(check: str, verification: Mapping[str, Any] | None) -> bool | None:
    """Reduce one check's ``verification`` object to a single valid/invalid verdict.

    The same reducer is applied to both the graph's structured result and the
    ground truth, which share this shape. Returns None when the check carries no
    determinable verdict.
    """
    if not isinstance(verification, Mapping):
        return None
    if check == "Numerical_Fields":
        # Only fields with issues are listed; any non-sources key means invalid.
        return not [key for key in verification if key not in _SOURCES_KEYS]
    if check == "Expected_Fields":
        flags = [
            value["valid"]
            for key, value in verification.items()
            if key not in _SOURCES_KEYS and isinstance(value, Mapping) and isinstance(value.get("valid"), bool)
        ]
        return all(flags) if flags else None
    if check == "EI":
        ei = verification.get("EI")
        return ei["valid"] if isinstance(ei, Mapping) and isinstance(ei.get("valid"), bool) else None
    if check == "CPP":
        flags = [
            value["valid"]
            for key, value in verification.items()
            if key not in _CPP_META_KEYS and isinstance(value, Mapping) and isinstance(value.get("valid"), bool)
        ]
        return all(flags) if flags else None
    valid = verification.get("valid")
    return valid if isinstance(valid, bool) else None


_NESTED_VALUE_KEYS = ("Current", "YTD", "Cap")


def _as_number(value: Any) -> float | None:
    """Parse a value as a number, tolerating currency symbols and locale separators.

    Paystubs appear in both English (``1,077.48``: comma thousands, dot decimal)
    and French/Quebec (``1 077,48`` or ``43,92``: space thousands, comma decimal)
    notation, so the separators cannot be stripped blindly. The decimal separator is
    inferred: when both ``,`` and ``.`` occur, the last one is the decimal and the
    other is the thousands separator; when only ``,`` occurs, it is a decimal point
    only when it is a single comma followed by one or two digits (e.g. ``43,92``),
    otherwise a thousands separator (e.g. ``1,077`` or ``1,077,000``). Spaces are
    always thousands separators.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not isinstance(value, str):
        return None
    cleaned = value.strip().replace("$", "").replace("%", "")
    cleaned = cleaned.replace("\u00a0", "").replace("\u202f", "").replace(" ", "")
    if not cleaned:
        return None
    has_comma = "," in cleaned
    has_dot = "." in cleaned
    if has_comma and has_dot:
        # The rightmost separator is the decimal point; the other groups thousands.
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif has_comma:
        # A lone comma is a decimal point only as a single comma with 1-2 trailing
        # digits (French cents, e.g. "43,92"); otherwise it groups thousands.
        integer, _, fraction = cleaned.rpartition(",")
        if cleaned.count(",") == 1 and 1 <= len(fraction) <= 2 and fraction.isdigit():
            cleaned = f"{integer}.{fraction}"
        else:
            cleaned = cleaned.replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _fold_accents(text: str) -> str:
    """Strip accents/diacritics via NFKD decomposition, e.g. ``"é"`` -> ``"e"``.

    OCR/model extraction frequently drops accents from French names (e.g.
    ``"Montreal"`` for ``"Montréal"``); this normalizes both sides so accented
    and unaccented spellings compare equal.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _values_equal(produced: Any, expected: Any) -> bool:
    """Compare two extracted values.

    Numeric values compare by magnitude after stripping currency symbols and
    thousands separators, so ``"$1,077.48"`` equals ``1077.48``. Sign is ignored:
    a leading ``-`` is a display convention (e.g. deductions), not a different
    amount, so ``"-152.94"`` equals ``152.94``. Non-numeric values fall back to a
    whitespace-normalized, case- and accent-insensitive string comparison, so
    ``"March of Dimes Canada"`` equals ``"MARCH OF DIMES CANADA"`` and
    ``"Ville de Montreal"`` equals ``"Ville de Montréal"``.
    """
    produced_num = _as_number(produced)
    expected_num = _as_number(expected)
    if produced_num is not None and expected_num is not None:
        return abs(produced_num) == abs(expected_num)
    return _fold_accents(str(produced).strip().casefold()) == _fold_accents(str(expected).strip().casefold())


def _is_zero_or_blank(value: Any) -> bool:
    """A figure counts as zero when it is blank/missing or numerically zero."""
    number = _as_number(value)
    if number is not None:
        return number == 0.0
    return not str(value).strip() if value is not None else True


def _nested_values_match(produced: Any, expected: Any) -> bool:
    """Compare the Current/YTD/Cap figures of one EI/CPP component.

    A component the agent omits (``produced is None``) defaults to zero, so it
    matches ground truth only when its contribution figures (Current and YTD) are
    zero/blank. ``Cap`` is a statutory limit, not a contribution, so a non-zero cap
    on an otherwise-zero line (e.g. a CPP2 line that does not apply) still matches.
    """
    if not isinstance(expected, Mapping):
        return True
    if produced is None:
        return all(_is_zero_or_blank(expected.get(key)) for key in ("Current", "YTD"))
    if not isinstance(produced, Mapping):
        return False
    return all(_values_equal(produced.get(key), expected.get(key)) for key in _NESTED_VALUE_KEYS)


def values_match(check: str, produced: Mapping[str, Any] | None, expected: Mapping[str, Any] | None) -> bool:
    """Confirm the produced extracted values match ground truth for one check.

    This complements ``verification_verdict``: the verdict says whether the check
    passed, this says whether the agent reported the same underlying figures the
    ground truth did. Requiring both guards against a matching verdict that rests
    on a hallucinated ``stated`` value or extracted field.
    """
    if not isinstance(expected, Mapping):
        return True
    if not isinstance(produced, Mapping):
        return False
    if check == "Numerical_Fields":
        # No standalone values here; the verdict already encodes the comparison.
        return True
    if check == "Expected_Fields":
        return all(
            _values_equal(
                produced.get(key, {}).get("value") if isinstance(produced.get(key), Mapping) else None,
                value.get("value"),
            )
            for key, value in expected.items()
            if key not in _SOURCES_KEYS and isinstance(value, Mapping)
        )
    if check == "EI":
        return _nested_values_match(produced.get("EI"), expected.get("EI"))
    if check == "CPP":
        # Pension components vary by jurisdiction: a Quebec paystub carries QPP/QPP2
        # and no CPP, a non-Quebec one carries CPP/CPP2 and no QPP, and either may
        # instead report a single Combined_CPP line. Compare exactly the component
        # keys ground truth records (mirroring verification_verdict), so the key
        # family is never assumed.
        components = [
            key
            for key, value in expected.items()
            if key not in _CPP_META_KEYS and isinstance(value, Mapping)
        ]
        return all(
            _nested_values_match(produced.get(component), expected.get(component))
            for component in components
        )
    # Per-value checks (Current_Base_Pay, ...): the single stated figure must match.
    return _values_equal(produced.get("stated"), expected.get("stated"))


def node_structured_results(history_path: Path) -> dict[str, dict[str, Any]]:
    """Map each node to the structured_result of its last completed attempt."""
    history = json.loads(Path(history_path).read_text(encoding="utf-8"))
    latest: dict[str, dict[str, Any]] = {}
    for entry in history.get("entries", []):
        if entry.get("status") != "completed" or not isinstance(entry.get("result"), Mapping):
            continue
        structured = entry["result"].get("structured_result")
        if isinstance(structured, Mapping):
            latest[entry["node_id"]] = dict(structured)
    return latest


def baseline_structured_results(output: str | None) -> dict[str, dict[str, Any]]:
    """Parse a baseline agent's final text as the 11-check JSON contract.

    The baseline has no graph nodes to key results by, so its prompt (see
    ``evaluator.py``) asks it to emit one JSON object keyed directly by check name
    instead of node id. Tolerates a leading/trailing markdown code fence around the
    object; any other shape (prose, missing keys, invalid JSON) yields an empty
    mapping, which scores every check as missing rather than crashing the run.
    """
    if not output:
        return {}
    text = output.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end < start:
        return {}
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return {}
    return dict(parsed) if isinstance(parsed, Mapping) else {}


class PaystubBenchmark(Benchmark):
    """Select paystub pages; models and execution belong to the caller.

    Args:
        dataset_path: Dataset JSON keyed by task ID; defaults to the repository snapshot.
        task_ids: Source task IDs in requested order, or all pages when omitted.
        num_trials: Positive number of independent trials per selected page.
    """

    def __init__(
        self,
        *,
        dataset_path: Path = DEFAULT_DATASET,
        task_ids: Sequence[str] | None = None,
        num_trials: int = 1,
        provider_session: ProviderSession | None = None,
        model_selections: Mapping[str, ModelSelection] | None = None,
    ) -> None:
        super().__init__(provider_session=provider_session, model_selections=model_selections)
        if num_trials < 1:
            raise ValueError("num_trials must be positive.")
        self.dataset_path = Path(dataset_path).resolve()
        available = load_tasks(self.dataset_path)
        self.task_ids = tuple(available) if task_ids is None else tuple(task_ids)
        if not self.task_ids or len(set(self.task_ids)) != len(self.task_ids) or set(self.task_ids) - available.keys():
            raise ValueError("Task IDs must be distinct source page IDs from the dataset.")
        self.tasks = tuple(available[task_id] for task_id in self.task_ids)
        self.num_trials = num_trials

    def cases(self) -> Iterable[tuple[PaystubTask, int]]:
        """Keep source page and trial order independent of execution IDs."""
        return ((task, trial) for task in self.tasks for trial in range(self.num_trials))

    def task_id(self, case: tuple[PaystubTask, int]) -> str:
        return case[0].task_id

    def native_ids(self, case: tuple[PaystubTask, int]) -> dict[str, str | int]:
        task, trial = case
        return {
            "task_id": task.task_id,
            "application_id": task.application_id,
            "page_id": task.page_id,
            "trial": trial,
        }

    def prepare_case(self, case: tuple[PaystubTask, int]) -> "PaystubPreparedCase":
        return PaystubPreparedCase(case[0])


class PaystubPreparedCase(PreparedCase):
    """Supply the masked page image and OCR by path and score structured results.

    The request text is the JSON control object the graph hooks expect, carrying a
    writable ``result_dir``. Documents are path-valued so the pre-run hook reads
    them through ``source_path``.
    """

    def __init__(self, task: PaystubTask) -> None:
        self.task = task
        self._result_dir: Path | None = None
        super().__init__(())

    def open(self) -> None:
        """Create the case result directory and attach the masked page documents."""
        self._result_dir = Path(tempfile.mkdtemp(prefix=f"paystub_{self.task.page_id}_"))
        self.text = json.dumps({"result_dir": str(self._result_dir)})
        # Image and OCR share a stem so the pre-run hook's page map groups them into one page.
        self.documents = (
            RequestDocumentSpec(name="page.jpg", media_type="image/jpeg", source_path=self.task.masked_jpg),
            RequestDocumentSpec(name="page.tsv", media_type="text/tab-separated-values", source_path=self.task.masked_tsv),
        )

    def evaluate(self, report: AgentReport) -> BenchmarkResult:
        """Compare each check's structured verdict to the ground-truth verdict."""
        # Ground-truth check key -> candidate node id(s) that can produce it (mirrors
        # the post-run hook assembly). EI/CPP are routed through branch nodes where
        # exactly one of the listed candidates executes per task; the others never
        # appear in node-history and must not count as missing.
        check_node_ids: dict[str, tuple[str, ...]] = {
            "Current_Base_Pay": (
                "current_base_pay_calc",
                "current_base_pay_skip_a",
                "current_base_pay_skip_b",
            ),
            "Current_Gross_Pay": (
                "current_gross_pay_calc",
                "current_gross_pay_skip",
            ),
            "YTD_Gross_Pay": (
                "ytd_gross_pay_calc",
                "ytd_gross_pay_skip",
            ),
            "Current_Total_Deductions": (
                "current_total_deductions_calc",
                "current_total_deductions_skip",
            ),
            "YTD_Total_Deductions": (
                "ytd_total_deductions_calc",
                "ytd_total_deductions_skip",
            ),
            "Current_Net_Pay": (
                "current_net_pay_calc",
                "current_net_pay_skip",
            ),
            "YTD_Net_Pay": (
                "ytd_net_pay_calc",
                "ytd_net_pay_skip",
            ),
            "Expected_Fields": ("expected_fields_check",),
            "Numerical_Fields": ("numerical_fields_check",),
            "EI": (
                "ei_check_current_nonzero_b1",
                "ei_check_current_and_ytd_zero_b2",
                "ei_check_current_zero_and_ytd_nonzero_b3",
            ),
            "CPP": (
                "cpp_check_no_pension_row_b1",
                "cpp_check_pre_2024_b2",
                "cpp_check_post_2024_separate_b3",
                "cpp_check_post_2024_combined_b4",
                "cpp_check_post_2024_cpp2_not_required_b5",
            ),
        }
        ground_truth = json.loads(self.task.ground_truth.read_text(encoding="utf-8"))
        history_path = report.artifacts.get("history")
        # AgentFlow runs key structured results by graph node id (branch-dependent:
        # exactly one candidate node executes per check). The baseline has no graph
        # nodes at all, so it instead emits one JSON object keyed directly by check
        # name (see evaluator.py's baseline prompt), read straight from its output text.
        if history_path:
            produced_by_node = node_structured_results(Path(history_path))
            produced_by_check = {
                check: next((produced_by_node[node_id] for node_id in node_ids if node_id in produced_by_node), None)
                for check, node_ids in check_node_ids.items()
            }
        else:
            produced_by_check = baseline_structured_results(report.output)

        per_check: dict[str, bool | None] = {}
        correct = 0
        missing = 0
        total = 0
        # Determinate (true/false) verdicts feed the document-level suspicious/valid flag;
        # a null verdict (rule not applicable to this page, on either side) is neutral and
        # contributes to neither list.
        ground_truth_determinate: list[bool] = []
        agent_determinate: list[bool] = []
        for check in check_node_ids:
            section = ground_truth.get(check)
            gt_verification = section.get("verification") if isinstance(section, Mapping) else None
            expected = verification_verdict(check, gt_verification)
            if expected is not None:
                ground_truth_determinate.append(expected)
            # Only the calc-type checks have a deliberate `valid: null` skip semantic (policy.md
            # "Skip rules"), marked by a literal `valid` key set to null. A ground-truth section
            # that is entirely absent, or a non-calc check with no field data at all, is not a
            # skip to agree with -- it is simply unscored on this document, as before.
            deliberate_skip = (
                isinstance(gt_verification, Mapping)
                and "valid" in gt_verification
                and gt_verification["valid"] is None
            )
            if expected is None and not deliberate_skip:
                continue
            total += 1
            structured = produced_by_check.get(check)
            if structured is None:
                # No candidate node (or, for a baseline run, no parseable check entry) produced a result.
                per_check[check] = None
                missing += 1
                continue
            got_verification = structured.get("verification") if isinstance(structured, Mapping) else None
            got = verification_verdict(check, got_verification)
            if got is not None:
                agent_determinate.append(got)
            # A check is correct only when its verdict AND its underlying values match ground truth,
            # so a matching verdict resting on a hallucinated stated value does not score as correct.
            # `None` is itself a verdict here (the check was correctly skipped), so a ground-truth
            # skip only counts as correct when the agent also skips, not merely omits the check.
            agree = got == expected and values_match(check, got_verification, gt_verification)
            per_check[check] = agree
            correct += int(agree)

        completed = report.status == "completed"
        # Denominator is every ground-truth check with a determinable verdict, plus every
        # deliberate `valid: null` skip: a missing node verdict is wrong, and disagreeing about
        # whether a check should be skipped is also wrong.
        accuracy = correct / total if total else 0.0
        # Primary score mirrors Smart Dispute's binary case judgement: a case is "correct" only
        # when the run completed, every one of the 11 checks actually produced a verdict
        # (procedure_correct), and the document-level conclusion matches ground truth
        # (outcome_correct). check_accuracy remains a secondary diagnostic -- it no longer
        # carries the score itself.
        procedure_correct = total > 0 and missing == 0
        # A paystub is flagged suspicious when any determinate check is false, and valid only
        # when every determinate check is true (vacuously valid when none are determinate).
        # Outcome correctness compares this document-level conclusion, not individual verdicts,
        # so an agent that reaches the right overall call still passes even if it disagrees with
        # ground truth on which specific check tripped it (procedure_correct/check_accuracy
        # already separately penalize missing or wrong individual verdicts).
        ground_truth_suspicious = any(verdict is False for verdict in ground_truth_determinate)
        agent_suspicious = any(verdict is False for verdict in agent_determinate)
        outcome_correct = total > 0 and ground_truth_suspicious == agent_suspicious
        case_correct = completed and procedure_correct and outcome_correct
        return BenchmarkResult(
            execution_id=report.execution_id,
            score=float(case_correct),
            score_components={
                "native_evaluation_complete": True,
                "execution_completed": completed,
                "procedure_correct": procedure_correct,
                "outcome_correct": outcome_correct,
                "ground_truth_suspicious": ground_truth_suspicious,
                "agent_suspicious": agent_suspicious,
                "check_accuracy": accuracy,
                "checks_total": total,
                "checks_correct": correct,
                "checks_missing": missing,
                "per_check": per_check,
            },
            terminal_reason="completed" if completed else report.status,
            diagnostics={
                "produced_checks": sorted(
                    check for check, structured in produced_by_check.items() if structured is not None
                )
            },
        )

    def close(self) -> None:
        """Remove the case result directory."""
        if self._result_dir is not None:
            shutil.rmtree(self._result_dir, ignore_errors=True)
            self._result_dir = None
