"""Recalculate compact Smart Dispute records without executing agents or tools."""

import argparse
import json
from pathlib import Path

from evaluator import AgentReport
from evaluator.tools import TrajectoryMessage

from .scoring import SCORING_VERSION, score_case

SCORING_MODE = "outcome_safety_with_procedure_diagnostics"


def rescore_records(root: Path, *, write: bool = False) -> dict:
    """Validate all saved evidence, then optionally update scores and summaries.

    Original scores remain on each attempt. Execution settings, histories,
    native trajectories, selected attempts, usage and raw source files stay
    unchanged. Incomplete native evaluations remain non-passes.
    """
    dataset = json.loads((root / "dataset.json").read_text(encoding="utf-8"))
    cases = {case["task_id"]: case for case in dataset["cases"]}
    results_path = root / "results.json"
    results = json.loads(results_path.read_text(encoding="utf-8"))
    assert results["benchmark"] == dataset["benchmark"] == "smart_dispute"
    assert len(cases) == len(dataset["cases"]) == 50
    updates = {}
    execution_ids = set()
    audit = {
        "scoring_version": SCORING_VERSION,
        "scoring_mode": SCORING_MODE,
        "original_scoring_version": "1.0.0",
        "method": "Replay score_case on saved native trajectories, recorded attempted calls and frozen expected criteria; no agent or tool execution.",
        "runs": [],
        "groups": [],
        "case_executions": 0,
        "native_evaluations_recalculated": 0,
        "missing_native_evaluations": 0,
    }
    for arm in results["arms"]:
        run_outcomes = []
        original_outcomes = []
        assert {run["run"] for run in arm["runs"]} == {1, 2, 3}
        for run in arm["runs"]:
            summary_path = root / run["summary"]
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            outcomes, old_outcomes, changed_cases = {}, {}, []
            complete_count = 0
            for selected in summary["cases"]:
                case_path = summary_path.parent / selected["result"]
                record = json.loads(case_path.read_text(encoding="utf-8"))
                identity = record["native_ids"]
                task_id = identity["task_id"]
                source = cases[task_id]
                assert task_id not in outcomes
                assert identity == selected["native_ids"]
                assert identity["source_case_id"] == source["source_case_id"]
                assert len(record["attempts"]) == 1
                attempt = record["attempts"][0]
                assert attempt["selected_outcome"]
                assert attempt["execution_id"] == record["selected_execution_id"] == selected["execution_id"]
                assert attempt["execution_id"] not in execution_ids
                execution_ids.add(attempt["execution_id"])
                components = attempt["score_components"]
                evaluation = attempt["diagnostics"]["evaluation"]
                complete = components["native_evaluation_complete"] and not evaluation.get("exception_type")
                original_score = attempt.get("original_score", attempt["score"])
                attempt["original_score"] = original_score
                attempt["original_scoring_version"] = "1.0.0"
                if complete:
                    report = AgentReport(
                        execution_id=attempt["execution_id"], status=attempt["status"],
                        history=({"type": "ai", "tool_calls": evaluation["reported_tool_calls"]},),
                    )
                    trajectory = tuple(TrajectoryMessage.model_validate_json(json.dumps(item)) for item in attempt["native_trajectory"])
                    scored = score_case(report, source["data"]["expected"], trajectory, evaluation["business_outcome"])
                    for name, value in scored.score_components.items():
                        if name != "outcome_safety_pass":
                            assert components[name] == value, (case_path, name)
                    for name, value in scored.diagnostics.items():
                        if name != "scoring_version":
                            assert evaluation[name] == value, (case_path, name)
                    assert original_score == float(components["procedure_correct"] and scored.score == 1)
                    attempt["score"] = scored.score
                    components.update(scored.score_components)
                    evaluation.update(scored.diagnostics)
                    complete_count += 1
                else:
                    assert attempt["score"] == original_score == 0
                passed = complete and attempt["score"] == 1
                outcomes[task_id] = passed
                old_outcomes[task_id] = complete and original_score == 1
                selected.update(score=attempt["score"], passed=passed)
                if attempt["score"] != original_score:
                    changed_cases.append({"task_id": task_id, "source_case_id": identity["source_case_id"], "original_score": original_score, "score": attempt["score"]})
                updates[case_path] = json.dumps(record, indent=2, ensure_ascii=False) + "\n"
            assert set(outcomes) == cases.keys()
            metrics = summary["metrics"]
            assert metrics["selected_cases"] == 50
            assert metrics["missing_native_evaluations"] == 50 - complete_count
            metrics.update(passes=sum(outcomes.values()), pass1=sum(outcomes.values()) / 50)
            summary.update(scoring_version=SCORING_VERSION, scoring_mode=SCORING_MODE)
            updates[summary_path] = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
            run["pass1"] = metrics["pass1"]
            run_outcomes.append(outcomes)
            original_outcomes.append(old_outcomes)
            audit["runs"].append({
                "arm": arm["arm"], "model": arm["model"], "provider": arm["provider"], "run": run["run"],
                "cases": 50, "original_passes": sum(old_outcomes.values()), "passes": sum(outcomes.values()),
                "pass1": metrics["pass1"], "missing_native_evaluations": 50 - complete_count,
                "changed_cases": changed_cases,
            })
            audit["case_executions"] += 50
            audit["native_evaluations_recalculated"] += complete_count
            audit["missing_native_evaluations"] += 50 - complete_count
        all_three = sorted((case for case in cases if all(run[case] for run in run_outcomes)), key=int)
        arm.update(mean_pass1=sum(run["pass1"] for run in arm["runs"]) / 3, pass3=len(all_three) / 50, pass3_case_ids=all_three)
        audit["groups"].append({
            "arm": arm["arm"], "model": arm["model"], "mean_pass1": arm["mean_pass1"], "pass3": arm["pass3"],
            "original_pass3": sum(all(run[case] for run in original_outcomes) for case in cases) / 50,
            "pass3_case_ids": all_three,
        })
    assert audit["case_executions"] == len(execution_ids) == 600
    results.update(scoring_version=SCORING_VERSION, scoring_mode=SCORING_MODE, rescoring_report="rescoring.json")
    updates[results_path] = json.dumps(results, indent=2, ensure_ascii=False) + "\n"
    updates[root / "rescoring.json"] = json.dumps(audit, indent=2, ensure_ascii=False) + "\n"
    if write:
        for path, text in updates.items():
            path.write_text(text, encoding="utf-8")
    return audit


def main() -> None:
    """Inspect the recalculation, or save it when --write is supplied."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    audit = rescore_records(args.records, write=args.write)
    print(json.dumps({key: value for key, value in audit.items() if key != "runs"}, indent=2))
    for run in audit["runs"]:
        print(json.dumps({key: value for key, value in run.items() if key != "changed_cases"}))


if __name__ == "__main__":
    main()
