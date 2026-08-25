"""Run a selected subset of the generated CCE0001 conversation suite."""

import argparse
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run generated CCE0001 conversation cases."
    )
    parser.add_argument(
        "--case",
        action="append",
        default=[],
        help="Case ID to run; repeat for multiple cases. Defaults to all cases.",
    )
    parser.add_argument(
        "--case-set",
        type=Path,
        help="JSON case-set manifest containing a cases[].case_id list.",
    )
    parser.add_argument("--limit", type=int)
    parser.add_argument(
        "--arm",
        choices=("graph", "llm-router", "baseline", "both", "all"),
        default="both",
    )
    parser.add_argument("--model", default="gpt-5.6-terra")
    parser.add_argument("--customer-model", default="gpt-5.6-terra")
    parser.add_argument(
        "--agent-provider",
        choices=("codex", "openrouter", "openrouter-haiku"),
        default="codex",
        help="Provider used by the tested graph, router, or baseline agent.",
    )
    parser.add_argument("--reasoning-effort", default="medium")
    parser.add_argument("--customer-reasoning-effort", default="medium")
    parser.add_argument(
        "--package",
        type=Path,
        default=PROJECT_ROOT / "graph" / "cce0001" / "package",
        help="Graph package used by the graph and LLM-router arms.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=1,
        help="Number of cases to run concurrently.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "results" / "dispute-policy-suite",
    )
    arguments = parser.parse_args()
    if arguments.workers < 1:
        parser.error("--workers must be at least 1.")

    case_dir = PROJECT_ROOT / "fixtures" / "dispute_policy_cases"
    paths = sorted(case_dir.glob("*.json"))
    selected = set(arguments.case)
    if arguments.case_set is not None:
        case_set = json.loads(arguments.case_set.read_text(encoding="utf-8"))
        try:
            selected.update(item["case_id"] for item in case_set["cases"])
        except (KeyError, TypeError) as error:
            raise ValueError(
                "Case-set manifest must contain a cases[].case_id list."
            ) from error
    if selected:
        paths = [path for path in paths if path.stem in selected]
        missing = selected - {path.stem for path in paths}
        if missing:
            raise ValueError("Unknown case IDs: " + ", ".join(sorted(missing)))
    if arguments.limit is not None:
        if arguments.limit < 1:
            raise ValueError("--limit must be at least 1.")
        paths = paths[: arguments.limit]
    if not paths:
        raise ValueError("No policy cases selected.")

    arguments.output_dir.mkdir(parents=True, exist_ok=True)
    runner = PROJECT_ROOT / "scripts" / "run_dispute_happy_path_simulation.py"

    def run_case(item: tuple[int, Path]) -> dict[str, object]:
        index, scenario_path = item
        case_output = arguments.output_dir / scenario_path.stem
        print(f"[{index}/{len(paths)}] starting {scenario_path.stem}", flush=True)
        command = [
            sys.executable,
            str(runner),
            "--scenario",
            str(scenario_path),
            "--output-dir",
            str(case_output),
            "--package",
            str(arguments.package),
            "--arm",
            arguments.arm,
            "--model",
            arguments.model,
            "--agent-provider",
            arguments.agent_provider,
            "--customer-model",
            arguments.customer_model,
            "--reasoning-effort",
            arguments.reasoning_effort,
            "--customer-reasoning-effort",
            arguments.customer_reasoning_effort,
        ]
        completed = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        summary: dict[str, object] = {
            "case_id": scenario_path.stem,
            "process_exit_code": completed.returncode,
        }
        for arm in ("graph", "llm-router", "baseline"):
            report_path = case_output / f"{arm}-report.json"
            if report_path.exists():
                report = json.loads(report_path.read_text(encoding="utf-8"))
                coverage = report["ordered_tool_coverage"]
                unordered = report["unordered_tool_coverage"]
                summary[arm] = {
                    "status": report["status"],
                    "final_reward": report["final_reward"],
                    "matched": coverage["matched"],
                    "total": coverage["total"],
                    "unordered_final_reward": report["evaluation_matrix"][
                        "unordered_tools"
                    ]["final_reward"],
                    "unordered_matched": unordered["matched"],
                    "unordered_total": unordered["total"],
                    "error": report.get("error"),
                }
        if completed.returncode != 0:
            summary["process_error"] = completed.stderr[-2000:]
        print(f"[{index}/{len(paths)}] finished {scenario_path.stem}", flush=True)
        return summary

    indexed_paths = list(enumerate(paths, start=1))
    with ThreadPoolExecutor(max_workers=arguments.workers) as executor:
        summaries = list(executor.map(run_case, indexed_paths))

    summary_path = arguments.output_dir / "summary.json"
    summary_path.write_text(
        json.dumps(summaries, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {summary_path}")


if __name__ == "__main__":
    main()
