"""Run the fixed 30+5 full-policy graph dataset with Claude Sonnet 5."""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import boto3
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL = "global.anthropic.claude-sonnet-5"
PROVIDER = "aws"
CASE_IDS = tuple(
    [f"p{index:02d}" for index in range(1, 31)]
    + ["p31", "p35", "p42", "p46", "p47"]
)


def selected_case_ids(limit: int | None = None) -> list[str]:
    """Resolve stable case IDs to their complete fixture names."""

    case_directory = PROJECT_ROOT / "fixtures" / "dispute_policy_cases"
    fixtures = {
        path.stem[:3]: path.stem
        for path in case_directory.glob("p*.json")
    }
    missing = [case_id for case_id in CASE_IDS if case_id not in fixtures]
    if missing:
        raise RuntimeError(
            "The 30+5 dataset references missing fixtures: "
            + ", ".join(missing)
        )
    selected = [fixtures[case_id] for case_id in CASE_IDS]
    return selected if limit is None else selected[:limit]


def default_output_directory() -> Path:
    """Return a timestamped result directory for one reproducible run."""

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return (
        PROJECT_ROOT
        / "results"
        / f"dispute-full-policy-sonnet5-30plus5-{timestamp}"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--limit",
        type=int,
        help="Run only the first N cases from the fixed 35-case dataset.",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=2,
        help="Number of cases to run concurrently (default: 2).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Result directory; defaults to a UTC-timestamped directory.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the selected cases and command without running models.",
    )
    arguments = parser.parse_args()
    if arguments.limit is not None and not 1 <= arguments.limit <= len(CASE_IDS):
        parser.error(f"--limit must be between 1 and {len(CASE_IDS)}.")
    if arguments.workers < 1:
        parser.error("--workers must be at least 1.")
    return arguments


def build_command(
    case_ids: list[str],
    output_directory: Path,
    workers: int,
) -> list[str]:
    """Build the existing suite runner command for the fixed experiment."""

    command = [
        sys.executable,
        str(PROJECT_ROOT / "scripts" / "run_dispute_policy_suite.py"),
    ]
    for case_id in case_ids:
        command.extend(("--case", case_id))
    command.extend(
        (
            "--arm",
            "graph",
            "--model",
            MODEL,
            "--agent-provider",
            PROVIDER,
            "--customer-model",
            "gpt-5.6-terra",
            "--reasoning-effort",
            "medium",
            "--customer-reasoning-effort",
            "medium",
            "--workers",
            str(workers),
            "--output-dir",
            str(output_directory),
        )
    )
    return command


def require_aws_credentials() -> None:
    """Fail before creating result artifacts when AWS credentials are absent."""

    load_dotenv(PROJECT_ROOT / ".env", override=False)
    if boto3.Session().get_credentials() is None:
        raise RuntimeError(
            "AWS credentials are unavailable. Configure the approved AWS "
            "credential chain before running the Sonnet 5 benchmark."
        )


def print_result_summary(output_directory: Path) -> None:
    """Print a compact success summary from the suite artifact."""

    summary_path = output_directory / "summary.json"
    if not summary_path.is_file():
        print(f"No summary was produced at {summary_path}", file=sys.stderr)
        return
    cases = json.loads(summary_path.read_text(encoding="utf-8"))
    completed = [case for case in cases if case["process_exit_code"] == 0]
    passed = [
        case
        for case in completed
        if case.get("graph", {}).get("final_reward") == 1
    ]
    print(
        json.dumps(
            {
                "output_directory": str(output_directory),
                "cases": len(cases),
                "completed": len(completed),
                "passed": len(passed),
                "failed_case_ids": [
                    case["case_id"] for case in cases if case not in passed
                ],
            },
            indent=2,
        )
    )


def main() -> int:
    arguments = parse_args()
    case_ids = selected_case_ids(arguments.limit)
    output_directory = (
        arguments.output_dir.resolve()
        if arguments.output_dir is not None
        else default_output_directory()
    )
    command = build_command(case_ids, output_directory, arguments.workers)
    print(f"Dataset: {len(case_ids)} of {len(CASE_IDS)} fixed cases")
    print("Cases: " + ", ".join(case_ids))
    print("Command: " + subprocess.list2cmdline(command))
    if arguments.dry_run:
        return 0

    try:
        require_aws_credentials()
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2

    completed = subprocess.run(
        command,
        cwd=PROJECT_ROOT,
        check=False,
    )
    print_result_summary(output_directory)
    return completed.returncode


if __name__ == "__main__":
    raise SystemExit(main())
