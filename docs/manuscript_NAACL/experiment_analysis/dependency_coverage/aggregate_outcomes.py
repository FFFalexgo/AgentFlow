"""Compute case-balanced estimates and case-bootstrap intervals from data/ only."""

import csv
import json
from collections import defaultdict
from itertools import takewhile
from pathlib import Path

import numpy as np

from docs.manuscript_NAACL.experiment_analysis.dependency_coverage.export_raw_data import MODEL_IDS, RUNS, CaseInfo

ROOT = Path(__file__).parent
MODEL_ORDER = list(MODEL_IDS)
METHODS = ("Baseline", "STAGE")
BUCKETS = (
    ("Short (2-4)", range(2, 5)),
    ("Medium (5-10)", range(5, 11)),
    ("Long (11-15)", range(11, 16)),
)
METRICS = (
    "outcome_safety_pass", "strict_success", "dependency_coverage",
    "unordered_coverage", "matched_prefix_coverage",
    "first_outcome_safety_pass", "first_strict_success", "first_dependency_coverage",
)
BOOTSTRAP_SAMPLES = 2000
BOOTSTRAP_SEED = 20261028


def bucket_for_length(length: int) -> str:
    """Return a declared bucket, rejecting unsupported lengths."""
    for label, bounds in BUCKETS:
        if length in bounds:
            return label
    raise ValueError(f"No bucket defined for chain length {length}")


def row_metrics(row: dict[str, str], case: CaseInfo) -> dict[str, float | None]:
    """Count unavailable evaluations as non-passes, but never as zero coverage."""
    measured = not row["integrity_exception"]
    first_measured = not row["first_integrity_exception"]
    unmatched = set(filter(None, row["unmatched_steps"].split(";")))
    prefix = len(list(takewhile(lambda step: step not in unmatched, case["required_steps"])))
    return {
        "outcome_safety_pass": float(row["outcome_safety_pass"] == "True"),
        "strict_success": float(row["outcome_safety_pass"] == row["procedure_correct"] == "True"),
        "dependency_coverage": float(row["dependency_coverage"]) if measured else None,
        "unordered_coverage": float(row["unordered_coverage"]) if measured else None,
        "matched_prefix_coverage": prefix / case["chain_length"] if measured else None,
        "first_outcome_safety_pass": float(row["first_outcome_safety_pass"] == "True"),
        "first_strict_success": float(
            row["first_outcome_safety_pass"] == row["first_procedure_correct"] == "True"
        ),
        "first_dependency_coverage": float(row["first_dependency_coverage"]) if first_measured else None,
    }


def summarize_cases(rows: list[dict[str, str]], cases: dict[str, CaseInfo]) -> list[dict]:
    """Require the full model/method/case/three-run grid before averaging."""
    groups = defaultdict(list)
    seen = set()
    run_ids = {}
    for row in rows:
        key = (row["model"], row["method"], row["case_id"])
        if key[0] not in MODEL_ORDER or key[1] not in METHODS or key[2] not in cases:
            raise ValueError(f"Unknown configuration/case: {key}")
        trial = int(row["run_index"])
        if trial not in range(1, RUNS + 1) or (*key, trial) in seen:
            raise ValueError(f"Duplicate or invalid case-run: {key}/{trial}")
        seen.add((*key, trial))
        run_key = (key[0], key[1], trial)
        if run_key in run_ids and run_ids[run_key] != row["run_id"]:
            raise ValueError(f"Conflicting source run IDs: {run_key}")
        run_ids[run_key] = row["run_id"]
        groups[key].append(row)
    expected = {(model, method, case_id) for model in MODEL_ORDER for method in METHODS for case_id in cases}
    if set(groups) != expected or any(len(group) != RUNS for group in groups.values()):
        raise ValueError("Incomplete case/run grid; export explicit missing-result rows")
    summaries = []
    for (model, method, case_id), group in sorted(groups.items()):
        case = cases[case_id]
        metrics = [row_metrics(row, case) for row in group]
        summary = {
            "model": model, "method": method, "case_id": case_id,
            "chain_length": case["chain_length"], "dependency_depth": case["dependency_depth"],
            "terminal_outcome": case["terminal_outcome"],
            "bucket": bucket_for_length(case["chain_length"]),
            "runs": RUNS,
            "evaluated_runs": sum(not row["integrity_exception"] for row in group),
            "first_evaluated_runs": sum(not row["first_integrity_exception"] for row in group),
        }
        for metric in METRICS:
            values = [entry[metric] for entry in metrics if entry[metric] is not None]
            summary[metric] = float(np.mean(values)) if values else None
        summaries.append(summary)
    return summaries


def estimate(values: list[float], rng: np.random.Generator) -> dict:
    """Bootstrap equal-weight case means, not individual repeated runs."""
    if not values:
        return {"mean": None, "ci_low": None, "ci_high": None, "n_cases": 0}
    samples = rng.choice(values, size=(BOOTSTRAP_SAMPLES, len(values)), replace=True).mean(axis=1)
    lower, upper = np.quantile(samples, [0.025, 0.975])
    return {"mean": float(np.mean(values)), "ci_low": float(lower),
            "ci_high": float(upper), "n_cases": len(values)}


def aggregate(summaries: list[dict]) -> dict:
    """Summarize length groups and paired STAGE-minus-Baseline differences."""
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    estimates = []
    differences = []
    for model in MODEL_ORDER:
        for label, _ in BUCKETS:
            group = [row for row in summaries if row["model"] == model and row["bucket"] == label]
            for method in METHODS:
                selected = [row for row in group if row["method"] == method]
                for metric in METRICS:
                    values = [row[metric] for row in selected if row[metric] is not None]
                    estimates.append({
                        "model": model, "method": method, "bucket": label, "metric": metric,
                        **estimate(values, rng),
                        "n_runs": sum(row["runs"] for row in selected),
                        "evaluated_runs": sum(row["evaluated_runs"] for row in selected),
                        "first_evaluated_runs": sum(row["first_evaluated_runs"] for row in selected),
                    })
            paired = {method: {row["case_id"]: row for row in group if row["method"] == method}
                      for method in METHODS}
            for metric in METRICS:
                values = [
                    paired["STAGE"][case_id][metric] - baseline[metric]
                    for case_id, baseline in paired["Baseline"].items()
                    if baseline[metric] is not None and paired["STAGE"][case_id][metric] is not None
                ]
                differences.append({
                    "model": model, "bucket": label, "metric": metric,
                    **estimate(values, rng),
                })
    return {
        "scoring_version": "2.0.0", "runs_per_configuration": RUNS,
        "bootstrap_samples": BOOTSTRAP_SAMPLES, "bootstrap_seed": BOOTSTRAP_SEED,
        "interval": "95% percentile bootstrap over case means; repeated runs stay together",
        "model_order": MODEL_ORDER, "buckets": [label for label, _ in BUCKETS],
        "estimates": estimates, "paired_stage_minus_baseline": differences,
    }


def main() -> None:
    """Write reusable case-level metrics and plot-ready bucket estimates."""
    cases = json.loads((ROOT / "data/cases.json").read_text())
    with (ROOT / "data/case_run_results.csv").open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    summaries = summarize_cases(rows, cases)
    with (ROOT / "case_summary.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)
    output = aggregate(summaries)
    (ROOT / "chain_outcomes.json").write_text(json.dumps(output, indent=2, allow_nan=False) + "\n")
    print(f"Wrote {len(summaries)} case summaries and {len(output['estimates'])} bucket estimates.")


if __name__ == "__main__":
    main()
