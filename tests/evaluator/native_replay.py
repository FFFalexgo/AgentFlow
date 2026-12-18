"""Script the actor and native model calls around AgentFlow's real job runner."""

import argparse
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest
from evaluator import Evaluator
from evaluator.registry import load_registry
from langchain_core.messages import AIMessage

from benchmark.integrations.exchange import Result
from benchmark.integrations.scheduled import ScheduledBenchmark, ScheduledEvaluator, write_results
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
) -> tuple[list[Result], ScriptedModel]:
    """Exercise the standard runner with prearranged replies on known fixture cases only."""
    runner.validate()
    cfg = runner.config
    manifest = runner.batch.manifest
    if manifest.method_id != "fixture" or not manifest.role_config_id.startswith("fixture-"):
        raise ValueError("Fixture method and roles are mandatory")
    if cfg.live or cfg.workers != 1 or manifest.retrieval.implementation != "full_document":
        raise ValueError("Use one offline worker with the full_document control")
    if cfg.output_dir.exists():
        raise FileExistsError("Use a fresh replay output directory")
    responses = []
    commands = []
    for item in runner.selected:
        commands.append(recorded_worker(benchmark, cfg.python, cfg.dataset_root, item.task_id, "pass"))
        steps = actions(cfg.dataset_root, item.task_id)
        steps.append(("Submit_Result_serve", {"summary": "Finished."}))
        responses.extend(
            AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": str(i)}])
            for i, (name, args) in enumerate(steps)
        )
    model = ScriptedModel(responses=responses)
    recorded = iter(commands)
    with pytest.MonkeyPatch.context() as patch, model_session(patch, model):
        patch.setattr(benchmark, "command", staticmethod(lambda python, root: next(recorded)))
        rows = Evaluator.run(runner)
    results = runner.export_results(rows)
    if len(model._contexts) != len(responses) or any(row.error_kind for row in results):
        raise ValueError("Incomplete fixture, inspect the restricted native logs and AgentFlow reports")
    scripted = []
    for result in results:
        scripted.append(result.model_copy(update={"usage": [
            dict(
                schema_version=1, execution_id=result.execution_id, role=role,
                provider="fixture", requested_model=requested, resolved_model="scripted",
                prompt_version="native-replay-v1", latency_seconds=None, input_tokens=None,
                output_tokens=None, cost=None, cache_hit=None, retries=0,
            )
            for role, requested in result.roles.model_dump().items()
            if role != "judge" or "semantic_0" in result.checks
        ]}))
    write_results(runner.output_dir, scripted)
    return scripted, model


def main(name: str, benchmark: type[ScheduledBenchmark], actions: Callable) -> None:
    """Replay a single registered benchmark using its ordinary TOML settings."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(f"benchmark/configs/{name}.toml"))
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    config = tomllib.loads(args.config.read_text("utf-8"))
    if args.manifest:
        config["manifest"] = args.manifest
    if args.output:
        config["output_dir"] = args.output
    runner = load_registry()[name].load()(config)
    results, _ = replay(runner, benchmark, actions)
    for result in results:
        print(result.task_id, result.termination, result.native_score)
