"""Script the actor and native model calls around AgentFlow's real job runner."""

import argparse
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
from evaluator import Evaluator
from evaluator.registry import load_registry
from langchain_core.messages import AIMessage

from benchmark.integrations.native_report import write_report
from benchmark.integrations.scheduled import ScheduledBenchmark, ScheduledEvaluator
from tests.evaluator.model_helpers import ScriptedModel
from tests.session_helpers import model_session


def recorded_worker(benchmark: type[ScheduledBenchmark], python: Path, root: Path, task: str, verdict: str) -> dict:
    """Keep the pinned harness and replace only its entry point with the local recording."""
    command = benchmark.command(python, root)
    script = Path(command["args"][3]).parent / "tests/native_replay.py"
    command["args"][3:] = [str(script), task, verdict]
    return command


def replay(
    runner: ScheduledEvaluator, benchmark: type[ScheduledBenchmark], actions: Callable,
) -> tuple[list[dict], ScriptedModel]:
    """Exercise the standard runner with prearranged replies on known fixture cases only."""
    runner.validate()
    cfg = runner.config
    if cfg.live or cfg.workers != 1:
        raise ValueError("Use one offline worker for scripted replays")
    responses = []
    commands = []
    for item in runner.selected:
        commands.append(recorded_worker(benchmark, cfg.interpreter, cfg.dataset_root, item.task_id, "pass"))
        steps = actions(cfg.dataset_root, item.task_id)
        steps.append(("Submit_Result_serve", {}))
        responses.extend(
            AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": str(i)}])
            for i, (name, args) in enumerate(steps)
        )
    model = ScriptedModel(responses=responses)
    recorded = iter(commands)
    models = {selection.model: model for selection in runner.model_selections.values()}
    with pytest.MonkeyPatch.context() as patch, model_session(patch, models=models):
        patch.setattr(benchmark, "command", staticmethod(lambda python, root: next(recorded)))
        rows = Evaluator.run(runner)
    write_report(runner.output_dir)
    results = [row["diagnostics"]["evaluation"]["native"] for row in rows]
    if len(model._contexts) != len(responses) or any(row["error_kind"] for row in results):
        raise ValueError(f"Incomplete fixture, inspect logs in {runner.output_dir}")
    return results, model


def main(name: str, benchmark: type[ScheduledBenchmark], actions: Callable) -> None:
    """Replay a single registered benchmark using its ordinary TOML settings."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(f"benchmark/configs/{name}.toml"))
    parser.add_argument("--dataset-root", type=Path)
    parser.add_argument("--graph-root", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    config = tomllib.loads(args.config.read_text("utf-8"))
    if args.dataset_root:
        config["dataset_root"] = args.dataset_root
    if args.graph_root:
        config["graph_root"] = args.graph_root
    if args.output:
        config["output_dir"] = args.output
    runner = load_registry()[name].load()(config)
    results, _ = replay(runner, benchmark, actions)
    for episode, result in zip(runner.selected, results, strict=True):
        print(episode.task_id, result["termination"], result["native_score"])
