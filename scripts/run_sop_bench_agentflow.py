"""Run an AgentFlow policy graph on SOP-Bench."""

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from sop_bench_adapter.agent import AgentFlowSOPBenchAgent
from sop_bench_adapter.metrics import write_benchmark_metrics
from sop_bench_adapter.smoke import validate_benchmark_inputs


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate an AgentFlow graph on SOP-Bench."
    )
    parser.add_argument(
        "--sop-bench-root",
        type=Path,
        default=PROJECT_ROOT / "benchmarks" / "SOP-Bench",
    )
    parser.add_argument("--benchmark", default="referral_abuse_detection_v2")
    parser.add_argument(
        "--package",
        type=Path,
        default=PROJECT_ROOT / "graph" / "referral_abuse_detection_v2",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=PROJECT_ROOT / "results" / "sopbench-agentflow",
    )
    parser.add_argument("--start-index", type=int, default=0)
    parser.add_argument("--num-tasks", type=int, default=30)
    parser.add_argument("--max-workers", type=int, default=5)
    parser.add_argument("--model", default="gpt-5.6-luna")
    parser.add_argument("--reasoning-effort", default="medium")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Discard saved task results and run the selected tasks again.",
    )
    arguments = parser.parse_args()
    if arguments.start_index < 0:
        parser.error("--start-index must be non-negative")
    if arguments.num_tasks < 1:
        parser.error("--num-tasks must be positive")
    if arguments.max_workers < 1:
        parser.error("--max-workers must be positive")

    benchmark_root = arguments.sop_bench_root.resolve()
    sys.path.insert(0, str(benchmark_root / "src"))
    from amazon_sop_bench import evaluate
    from amazon_sop_bench.benchmarks.loader import BenchmarkLoader
    import amazon_sop_bench.evaluation.evaluator as evaluator_module

    benchmark = BenchmarkLoader().load(arguments.benchmark)
    smoke = validate_benchmark_inputs(benchmark)
    print("Input smoke test passed:")
    print(json.dumps(smoke, indent=2, default=str))
    if arguments.start_index >= len(benchmark.tasks):
        parser.error("--start-index exceeds the benchmark size")
    stop_index = arguments.start_index + arguments.num_tasks
    benchmark.tasks = benchmark.tasks[arguments.start_index:stop_index]
    evaluator_module.load_benchmark = lambda _: benchmark

    output_dir = arguments.output_dir.resolve()
    agent = AgentFlowSOPBenchAgent(
        arguments.package.resolve(),
        provider="codex",
        workspace_root=output_dir / "workspaces",
        model_id=arguments.model,
        reasoning_effort=arguments.reasoning_effort,
    )
    result = evaluate(
        benchmark_name=arguments.benchmark,
        agent=agent,
        max_tasks=None,
        max_workers=arguments.max_workers,
        output_dir=output_dir,
        resume=not arguments.overwrite,
    )
    metrics = write_benchmark_metrics(output_dir, benchmark, agent)
    print(json.dumps(result, indent=2, default=str))
    print(json.dumps(metrics, indent=2, default=str))


if __name__ == "__main__":
    main()
