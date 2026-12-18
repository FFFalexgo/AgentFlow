"""Calculate RQ3 metrics from the local AgentFlow run directory."""

import json
from collections import Counter, defaultdict
from pathlib import Path
from random import Random
from statistics import mean, quantiles


def summarize(items: list[tuple[dict, dict]]) -> dict:
    """Count every scheduled trial and distinguish unavailable grades from failures."""
    graded = [row for _, row in items if row.get("passed") is not None]
    wins = sum(row["passed"] for row in graded)
    scores = [row["native_score"] for row in graded if row.get("native_score") is not None]
    expected = checked = restricted = violations = unknown = 0
    for episode, row in items:
        names = set(episode["required"])
        checks = row.get("checks", {})
        expected += len(names)
        checked += sum(checks.get(name) in ("pass", "fail") for name in names)
        rules = names & {"forbidden", "collateral"}
        if rules:
            restricted += 1
            if any(checks.get(name) == "fail" for name in rules):
                violations += 1
            elif any(checks.get(name) != "pass" for name in rules):
                unknown += 1
    statuses = Counter()
    for _, row in items:
        if not row:
            statuses["missing"] += 1
        else:
            statuses[row["error_kind"] or ("pass" if row["passed"] else "fail")] += 1
    return {
        "W": wins, "N": len(items), "G": len(graded),
        "success_pct": 100 * wins / len(items), "coverage_pct": 100 * len(graded) / len(items),
        "graded_pct": 100 * wins / len(graded) if graded else None,
        "reason": "incomplete" if len(graded) < len(items) else None, "statuses": dict(statuses),
        "native_n": len(scores), "native_score": mean(scores) if scores else None,
        "assertions": expected, "assertions_checked": checked,
        "restricted": restricted, "violations": violations, "unknown_violations": unknown,
        "termination": dict(Counter(row.get("termination", "missing") for _, row in items)),
    }


def _resources(items: list[tuple[dict, dict]]) -> dict:
    """Sum observed usage by role without treating missing measurements as zero."""
    by_role = defaultdict(list)
    for _, outcome in items:
        for entry in outcome.get("usage", []):
            tokens = entry.get("tokens") or {}
            by_role[entry["role"]].append({
                "input_tokens": tokens.get("input_tokens", tokens.get("prompt_tokens")),
                "output_tokens": tokens.get("output_tokens", tokens.get("completion_tokens")),
                "cost": entry.get("cost"), "latency_seconds": entry.get("latency_seconds"),
            })
    totals = {}
    for role, records in by_role.items():
        totals[role] = {"records": len(records)}
        for key in records[0]:
            values = [record[key] for record in records]
            totals[role][key] = None if None in values else sum(values)
    return totals


def _read_run(directory: Path) -> tuple[dict, list[tuple[dict, dict]]]:
    """Keep missing jobs in the denominator and reconcile native identities."""
    settings = json.loads((directory / "run_settings.json").read_bytes())
    episodes = json.loads((directory / "trials.json").read_bytes())
    rows = json.loads((directory / "summary.json").read_bytes())
    outcomes = {}
    for row in rows:
        ids = row["native_ids"]
        key = ids["schedule_id"], ids["native_task"], ids["trial"]
        if key in outcomes:
            raise ValueError("Duplicate native result")
        outcome = row["diagnostics"]["evaluation"]["native"]
        if outcome["error_kind"] == "controller_failed" and row.get("result"):
            result = Path(row["result"]).resolve()
            if result.is_relative_to(directory.resolve()) and result.is_file():
                history = json.loads(result.read_bytes())["history"]
                entries = history.get("entries", []) if isinstance(history, dict) else []
                codes = {error["code"] for error in entries[-1]["errors"]} if entries else set()
                if "provider_failure" in codes:
                    outcome.update(error_kind="infra_error", passed=None)
                elif "invalid_output" in codes:
                    outcome.update(error_kind="invalid_output", passed=False)
        outcomes[key] = outcome
    items = []
    for episode in episodes:
        key = episode["execution_id"], episode["task_id"], episode["trial"]
        items.append((episode, outcomes.pop(key, {})))
    if outcomes:
        raise ValueError("Unexpected native result")
    return settings, items


def _compare(left: list[tuple[dict, dict]], right: list[tuple[dict, dict]]) -> dict:
    """Resample whole tasks within each domain, keeping repeated trials together."""
    a, b = [
        {(e["scope_id"], e["task_id"], e["trial"]): row.get("passed") for e, row in items}
        for items in (left, right)
    ]
    aligned = sorted(a.keys() & b.keys())
    differences = defaultdict(int)
    incomplete = []
    wins = losses = 0
    for key in aligned:
        differences[key[:2]] += int(a[key] is True) - int(b[key] is True)
        if a[key] is None or b[key] is None:
            incomplete.append(key)
        else:
            wins += a[key] and not b[key]
            losses += b[key] and not a[key]
    strata = defaultdict(list)
    for (domain, _), value in differences.items():
        strata[domain].append(value)
    low = high = None
    reason = None
    if not aligned or incomplete or a.keys() != b.keys():
        reason = "incomplete_schedule"
    elif all(len(tasks) == 1 for tasks in strata.values()):
        reason = "insufficient_tasks"
    else:
        rng = Random(0)
        samples = [
            100 * sum(sum(rng.choices(tasks, k=len(tasks))) for tasks in strata.values()) / len(aligned)
            for _ in range(2000)
        ]
        limits = quantiles(samples, n=40, method="inclusive")
        low, high = limits[0], limits[-1]
    return {
        "aligned": len(aligned), "wins": wins, "losses": losses, "incomplete": incomplete,
        "missing_left": sorted(b.keys() - a.keys()), "missing_right": sorted(a.keys() - b.keys()),
        "difference_pp": 100 * sum(differences.values()) / len(aligned) if aligned else None,
        "ci_low_pp": low, "ci_high_pp": high, "reason": reason,
    }


def write_report(directory: Path, compare: Path | None = None) -> dict:
    """Summarize independent trials and optionally compare two matched runs."""
    settings, items = _read_run(directory)
    trials = defaultdict(list)
    tasks = defaultdict(list)
    for episode, result in items:
        trials[episode["trial"]].append((episode, result))
        tasks[episode["task_id"]].append(result.get("passed"))
    report = {
        "benchmark": settings["benchmark"], "live": settings["live"],
        "trials": {str(i): summarize(items) for i, items in trials.items()},
    }
    if settings["live"]:
        for trial, records in trials.items():
            report["trials"][str(trial)]["resources"] = _resources(records)
    if settings["num_trials"] == 3:
        complete = [values for values in tasks.values() if len(values) == 3 and None not in values]
        report["reliability"] = {
            "complete_tasks": len(complete), "incomplete_tasks": len(tasks) - len(complete),
            "all_3": mean(all(group) for group in complete) if complete else None,
            "any_3": mean(any(group) for group in complete) if complete else None,
        }
    if compare is not None:
        other, reference = _read_run(compare)
        for key in ("benchmark", "live", "scorer_version", "judge_prompt", "models", "judge", "simulator",
                    "max_turns", "timeout", "num_trials", "conversation_mode", "node_recursion_limit"):
            if settings[key] != other[key]:
                raise ValueError(f"Cannot pair runs with differing {key}")
        report["paired"] = _compare(items, reference)
    (directory / "rq3.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--compare", type=Path)
    args = parser.parse_args()
    write_report(args.directory, args.compare)
