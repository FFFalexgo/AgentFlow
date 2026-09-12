"""Prepare tau2 selections and judge preflight for the shared experiment runner."""

import json
import argparse
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from evaluator import ModelProvider, PolicyGraph
from evaluator.tools import TrajectoryMessage
from benchmark.experiments import BenchmarkFactory

from .dataset import _DEFAULT_DATASET_ROOT, load_tasks, validate_native_task
from .provider import Tau2Benchmark, Tau2Config
from .scoring import judge_assertions
from .tools import SOURCE_ROOT

SOURCE_REVISION = "672227c6b6676edc20d57ea53b7000262aae77b9"
BASELINE_PROMPT = "Help the customer using the supplied domain policy and tools. Use ask_customer to communicate with the customer."


def load_baseline_prompt(config: Tau2Config) -> str:
    """Load this domain's policy into caller-supplied baseline instructions, outside case input."""
    filenames = {
        "retail": ("policy.md",),
        "telecom": ("main_policy.md", "tech_support_manual.md"),
    }[config.domain]
    folder = (config.dataset_root or _DEFAULT_DATASET_ROOT) / "domains" / config.domain
    policies = [(folder / name).read_text(encoding="utf-8") for name in filenames]
    return "\n\n".join([BASELINE_PROMPT, *policies])


def _benchmark(config: Tau2Config, models: Mapping[str, BaseChatModel]) -> Tau2Benchmark:
    return Tau2Benchmark(config, models["simulator"], judge_model=models.get("judge"))


def prepare(
    configs: Sequence[Tau2Config], provider: ModelProvider, output_dir: Path,
) -> tuple[dict[str, list[BenchmarkFactory]], dict[str, dict[str, Any]]]:
    """Validate tau2 selections and return worker factories with per-domain provenance.

    Each factory selects one task and retains its configured serial trials. Check required simulator/judge roles before model calls. When selected tasks require NL assertions, probe the judge once and save judge_probe.json separately from task scores. This preflight may open clients and write the probe; run() subsequently owns task execution and persistence.

    Args:
        configs: One nonempty task selection per domain. Omit task_ids to use every task in the selected split, or supply explicit IDs.
        provider: Caller-configured model roles used by preflight and execution.
        output_dir: Experiment directory without an existing summary or judge probe.

    Returns:
        Groups and per-group provenance for benchmark.experiments.run. Callers may add their own source/settings metadata to the returned provenance.

    Raises:
        ValueError: Selections, task data, or required model roles are invalid.
        FileExistsError: The output contains an experiment summary or probe.
        Exception: Judge invocation or response validation fails before execution.
    """
    if not configs or len({config.domain for config in configs}) != len(configs):
        raise ValueError("Supply one configuration per domain.")
    if {"agent", "simulator"} - provider.model_ids.keys():
        raise ValueError("Tau2 requires agent and simulator models.")
    if any((output_dir / filename).exists() for filename in ("summary.json", "judge_probe.json")):
        raise FileExistsError("The experiment summary or judge probe already exists.")
    groups, provenance, needs_judge = {}, {}, False
    for config in configs:
        tasks = load_tasks(config.domain, dataset_root=config.dataset_root, task_ids=config.task_ids, task_split=config.task_split)
        if not tasks:
            raise ValueError("Each domain selection must contain tasks.")
        for task in tasks:
            validate_native_task(task)
            criteria = task.raw.get("evaluation_criteria") or {}
            needs_judge |= "NL_ASSERTION" in criteria.get("reward_basis", ["DB", "COMMUNICATE"]) and bool(criteria.get("nl_assertions"))
        groups[config.domain] = [partial(_benchmark, replace(config, task_ids=(task.id,))) for task in tasks]
        provenance[config.domain] = {
            "domain": config.domain, "task_ids": tuple(task.id for task in tasks),
            "split": config.task_split, "num_trials": config.num_trials,
            "scoring_mode": "native", "max_ask_customer": config.max_ask_customer,
            "max_user_tool_turns": config.max_user_tool_turns,
            "source_revision": SOURCE_REVISION, "data_revision": SOURCE_REVISION,
            "source_loading": "direct", "tau2_source_root": str(SOURCE_ROOT), "simulator_seed": None,
        }
    if needs_judge and "judge" not in provider.model_ids:
        raise ValueError("Selected tasks require a judge model.")
    if needs_judge:
        with provider.open() as models:
            probe = judge_assertions((TrajectoryMessage(role="assistant", content="Hello"),), ["The agent said Hello."], models["judge"])
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "judge_probe.json").write_text(json.dumps({"valid_response": True, "outcomes": probe}), encoding="utf-8")
    return groups, provenance


def add_cli_arguments(parser: argparse.ArgumentParser) -> None:
    """Add Tau2 selection flags without putting domain configuration in the runner."""
    parser.add_argument("--domains", nargs="+", choices=("retail", "telecom"), default=["retail", "telecom"])
    parser.add_argument("--split", default="test")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--task-ids", nargs="+")
    selection.add_argument("--task-indices", nargs="+", type=int, help="Source indices, requiring exactly one domain.")
    parser.add_argument("--num-trials", type=int, default=1)
    parser.add_argument("--max-ask-customer", type=int, default=40)
    parser.add_argument("--max-user-tool-turns", type=int, default=20)
    parser.add_argument("--dataset-root", type=Path)
    parser.add_argument("--graph-root", type=Path, default=Path("benchmark/graph/tau2"))
    parser.add_argument("--expected-node-limit", type=int, default=80, help="Verify the existing AgentFlow executor limit; does not alter executor code.")


def select_cli(args: argparse.Namespace) -> tuple[list[Tau2Config], dict[str, PolicyGraph], dict[str, str]]:
    """Resolve and validate exact task IDs and graphs before clients or output creation."""
    if len(set(args.domains)) != len(args.domains):
        raise ValueError("Select each domain once.")
    if (args.task_ids or args.task_indices) and len(args.domains) != 1:
        raise ValueError("Task IDs/indices require exactly one domain.")
    if args.max_retries and args.num_trials != 1:
        raise ValueError("Use num_trials=1 with retries, or max_retries=0 for independent trials.")
    if "agentflow" in args.agents:
        from executor.node_executor import NODE_RECURSION_LIMIT
        if args.expected_node_limit != NODE_RECURSION_LIMIT:
            raise ValueError(f"Expected node limit {args.expected_node_limit}, but executor uses {NODE_RECURSION_LIMIT}.")
    configs, graphs, prompts = [], {}, {}
    for domain in args.domains:
        tasks = load_tasks(domain, dataset_root=args.dataset_root, task_split=args.split,
                           task_ids=tuple(args.task_ids) if args.task_ids else None)
        if args.task_indices:
            by_index = {task.index: task for task in tasks}
            if len(set(args.task_indices)) != len(args.task_indices) or set(args.task_indices) - by_index.keys():
                raise ValueError("Source indices must be distinct and belong to the selected split.")
            tasks = [by_index[index] for index in args.task_indices]
        if not tasks:
            raise ValueError("Selection contains no tasks.")
        for task in tasks:
            validate_native_task(task)
        config = Tau2Config(domain=domain, task_ids=tuple(task.id for task in tasks), dataset_root=args.dataset_root,
                            task_split=args.split, num_trials=args.num_trials, max_ask_customer=args.max_ask_customer,
                            max_user_tool_turns=args.max_user_tool_turns)
        configs.append(config)
        if "agentflow" in args.agents:
            graphs[domain] = PolicyGraph.load(args.graph_root / domain / "package")
        if "baseline" in args.agents:
            prompts[domain] = load_baseline_prompt(config)
    return configs, graphs, prompts
