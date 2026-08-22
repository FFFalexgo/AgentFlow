"""Automatically finish the queued Haiku compatibility benchmark runs."""

import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"
CURRENT = RESULTS / "dispute-policy-suite-agentflow-haiku45-compat-35-run2-20260821"
RUNS = (
    ("graph", "dispute-policy-suite-agentflow-haiku45-compat-35-run3-20260821"),
    ("baseline", "dispute-policy-suite-baseline-haiku45-compat-35-run2-20260821"),
    ("baseline", "dispute-policy-suite-baseline-haiku45-compat-35-run3-20260821"),
)


def case_names() -> list[str]:
    selected = {
        "p31_corporate_fraud_no_form_path",
        "p35_tsys_50_regular_boundary",
        "p42_nccs_recurring_under_50_regular_exception",
        "p46_nonfraud_canadian_mail_path",
        "p47_us_nonfraud_direct_form_path",
    }
    return [
        path.stem
        for path in sorted((ROOT / "fixtures" / "dispute_policy_cases").glob("p*.json"))
        if path.stem[:3] in {f"p{i:02d}" for i in range(1, 31)} or path.stem in selected
    ]


def completed_count(directory: Path, report_name: str) -> int:
    return sum((directory / case / report_name).exists() for case in case_names())


def wait_for(directory: Path, report_name: str) -> None:
    while completed_count(directory, report_name) < len(case_names()):
        time.sleep(20)


def run(arm: str, name: str) -> None:
    output = RESULTS / name
    output.mkdir(parents=True, exist_ok=False)
    command = [str(ROOT / ".venv" / "Scripts" / "python.exe"), "scripts/run_dispute_policy_suite.py"]
    for case in case_names():
        command.extend(("--case", case))
    command.extend((
        "--arm", arm,
        "--model", "anthropic/claude-haiku-4.5",
        "--agent-provider", "openrouter-haiku",
        "--customer-model", "gpt-5.6-terra",
        "--reasoning-effort", "medium",
        "--customer-reasoning-effort", "medium",
        "--workers", "2",
        "--output-dir", str(output),
    ))
    report = "graph-report.json" if arm == "graph" else "baseline-report.json"
    with (RESULTS / f"{name}.runner.log").open("w", encoding="utf-8") as log:
        subprocess.run(command, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, check=False)
    if completed_count(output, report) != len(case_names()):
        raise RuntimeError(f"{name} ended without all case reports")


wait_for(CURRENT, "graph-report.json")
for arm, name in RUNS:
    run(arm, name)
