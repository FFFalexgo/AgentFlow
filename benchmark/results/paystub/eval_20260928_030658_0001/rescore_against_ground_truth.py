"""Re-score a paystub eval run's produced results against a given ground_truth.json.

Reuses the exact verdict/value-matching logic from
benchmark.integrations.paystub.provider so the result matches what the
evaluator itself would compute, just against an alternate ground truth file.

Usage:
    python rescore_against_ground_truth.py <run_dir> <ground_truth_path>

Example:
    python rescore_against_ground_truth.py \\
        benchmark/results/paystub/eval_20261008_183837_0001/agentflow/paystub \\
        benchmark/results/paystub/eval_20260928_030658_0001/ground_truth.json
"""

import argparse
import json
import sys
from pathlib import Path


def _repo_root(start: Path) -> Path:
    """Walk up from `start` to find the repo root (marked by pyproject.toml)."""
    for candidate in (start, *start.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    raise RuntimeError(f"Could not locate repo root (pyproject.toml) above {start}")


REPO_ROOT = _repo_root(Path(__file__).resolve().parent)
sys.path.insert(0, str(REPO_ROOT / "benchmark"))
sys.path.insert(0, str(REPO_ROOT / "src"))

from integrations.paystub.provider import values_match, verification_verdict  # noqa: E402

NODE_RESULT_KEYS = {
    "current_base_pay_check": "Current_Base_Pay",
    "current_gross_pay_check": "Current_Gross_Pay",
    "ytd_gross_pay_check": "YTD_Gross_Pay",
    "current_total_deductions_check": "Current_Total_Deductions",
    "ytd_total_deductions_check": "YTD_Total_Deductions",
    "current_net_pay_check": "Current_Net_Pay",
    "ytd_net_pay_check": "YTD_Net_Pay",
    "expected_fields_check": "Expected_Fields",
    "numerical_fields_check": "Numerical_Fields",
    "ei_check": "EI",
    "cpp_check": "CPP",
}


def latest_result_path(job_dir: Path) -> Path:
    attempts = sorted(job_dir.glob("attempt_*"), key=lambda p: int(p.name.split("_")[1]))
    latest = attempts[-1]
    (result_file,) = latest.glob("*/result.json")
    return result_file


def node_structured_results(history: dict) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for entry in history.get("entries", []):
        if entry.get("status") != "completed" or not isinstance(entry.get("result"), dict):
            continue
        structured = entry["result"].get("structured_result")
        if isinstance(structured, dict):
            latest[entry["node_id"]] = structured
    return latest


def score_case(produced: dict[str, dict], ground_truth: dict) -> dict:
    per_check: dict[str, bool | None] = {}
    correct = 0
    missing = 0
    total = 0
    for node_id, check in NODE_RESULT_KEYS.items():
        section = ground_truth.get(check)
        gt_verification = section.get("verification") if isinstance(section, dict) else None
        expected = verification_verdict(check, gt_verification)
        deliberate_skip = (
            isinstance(gt_verification, dict) and "valid" in gt_verification and gt_verification["valid"] is None
        )
        if expected is None and not deliberate_skip:
            continue
        total += 1
        structured = produced.get(node_id)
        if structured is None:
            per_check[check] = None
            missing += 1
            continue
        got_verification = structured.get("verification") if isinstance(structured, dict) else None
        got = verification_verdict(check, got_verification)
        agree = got == expected and values_match(check, got_verification, gt_verification)
        per_check[check] = agree
        correct += int(agree)
    accuracy = correct / total if total else 0.0
    return {
        "check_accuracy": accuracy,
        "checks_total": total,
        "checks_correct": correct,
        "checks_missing": missing,
        "per_check": per_check,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("run_dir", type=Path, help="Path to the <agent>/<group> results directory (contains job_* folders)")
    parser.add_argument("ground_truth_path", type=Path, help="Path to the ground_truth.json to score against")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    ground_truth_all = json.loads(args.ground_truth_path.read_text(encoding="utf-8"))
    job_dirs = sorted(args.run_dir.glob("job_*"), key=lambda p: int(p.name.split("_")[1]))

    results = []
    for job_dir in job_dirs:
        result_path = latest_result_path(job_dir)
        result = json.loads(result_path.read_text(encoding="utf-8"))
        task_id = result["native_ids"]["task_id"]
        history = result.get("history", {})
        produced = node_structured_results(history)
        gt = ground_truth_all.get(task_id, {})
        score = score_case(produced, gt)
        results.append({"job": job_dir.name, "task_id": task_id, **score})

    print(f"{'job':<8}{'task_id':<9}{'accuracy':<10}{'correct/total':<15}missing")
    for r in results:
        print(
            f"{r['job']:<8}{r['task_id']:<9}{r['check_accuracy']:<10.4f}"
            f"{r['checks_correct']}/{r['checks_total']:<13} {r['checks_missing']}"
        )

    overall = sum(r["check_accuracy"] for r in results) / len(results)
    print(f"\nMean check_accuracy across {len(results)} tasks: {overall:.4f}")

    print("\nPer-check disagreements:")
    for r in results:
        bad = {k: v for k, v in r["per_check"].items() if v is not True}
        if bad:
            print(f"  task {r['task_id']}: {bad}")


if __name__ == "__main__":
    main()
