"""Run graph-online and raw-policy-online on the first production happy path."""

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from codex import CodexAppServerChatModel
from dispute_benchmark.experiments import (
    run_full_policy_online,
    run_graph_online,
)
from dispute_benchmark.fixture import load_checkpoints
from executor.graph import PolicyGraph


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compare typed-graph and full-policy online execution."
    )
    parser.add_argument(
        "--scenario",
        type=Path,
        default=PROJECT_ROOT / "fixtures" / "dispute_happy_path_mock.json",
    )
    parser.add_argument(
        "--package",
        type=Path,
        default=PROJECT_ROOT / "graph" / "cce0001" / "package",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "results" / "dispute-happy-path-experiments",
    )
    parser.add_argument("--model", default="gpt-5.6-luna")
    parser.add_argument("--reasoning-effort", default="medium")
    arguments = parser.parse_args()

    scenario = json.loads(arguments.scenario.read_text(encoding="utf-8"))
    source = PROJECT_ROOT / scenario["source"]
    checkpoints = load_checkpoints(source)
    graph = PolicyGraph.load(arguments.package)
    arguments.output_dir.mkdir(parents=True, exist_ok=True)

    graph_report = run_graph_online(
        graph=graph,
        scenario=scenario,
        checkpoints=checkpoints,
        workspace_store_root=arguments.output_dir / "graph-runtime",
        provider="codex",
        model=arguments.model,
        reasoning_effort=arguments.reasoning_effort,
    )
    (arguments.output_dir / "graph-online-report.json").write_text(
        json.dumps(graph_report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    baseline_model = CodexAppServerChatModel(
        model=arguments.model,
        reasoning_effort=arguments.reasoning_effort,
    )
    try:
        baseline_report = run_full_policy_online(
            policy=(arguments.package / "policy.md").read_text(encoding="utf-8"),
            scenario=scenario,
            checkpoints=checkpoints,
            model=baseline_model,
        )
    finally:
        baseline_model.close()
    (arguments.output_dir / "full-policy-online-report.json").write_text(
        json.dumps(baseline_report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    comparison = {"graph": graph_report, "full_policy": baseline_report}
    print(json.dumps(comparison, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
