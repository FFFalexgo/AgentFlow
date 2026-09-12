"""Run named benchmark groups through shared agents, model scopes, and persistence."""

import asyncio
import argparse
import json
import os
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from threading import Lock
from time import perf_counter
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel

from evaluator import (
    AgentFlow, BaselineDeepAgent, Benchmark, ModelProvider, PolicyGraph,
    save_run_results, save_summary,
)

BenchmarkFactory = Callable[[Mapping[str, BaseChatModel]], Benchmark]


def run(
    groups: Mapping[str, Sequence[BenchmarkFactory]], provider: ModelProvider, output_dir: Path, *,
    graphs: Mapping[str, PolicyGraph] | None = None,
    agents: Sequence[str] = ("agentflow",), workers: int = 5, max_steps: int = 200,
    baseline_prompt: str | Mapping[str, str] = "Complete the supplied task using its instructions and tools.",
    provenance: Mapping[str, Mapping[str, Any]] | None = None,
    conversation_mode: Literal["latest", "full"] = "full",
    max_retries: int = 0, progress_interval: float = 120,
    metrics: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """Execute fresh benchmark factories with one worker pool across all groups.

    Each factory receives a worker's private role models and returns a fresh Benchmark with its native case selection. The shared evaluator runs that benchmark's cases serially. With retries disabled, a factory may select several cases or trials. Retryable factories select one case. Agent/group/factory/case order is preserved in saved results, regardless of completion order.

    Args:
        groups: Output group names mapped to nonempty sequences of benchmark constructors. Constructors must create independent mutable state on every call, including when comparing agents.
        provider: Opens and closes worker-owned models; only the agent role is required here. Constructors consume any additional roles their benchmark needs.
        output_dir: Artifact directory; an existing summary is rejected to prevent replacing another experiment.
        graphs: Loaded policy graphs keyed by group, required only for AgentFlow.
        agents: Agentflow, baseline, or both in the requested order.
        workers: Positive maximum concurrent factories across all agents and groups.
        max_steps: Positive DeepAgent graph-step budget.
        baseline_prompt: Baseline system instructions, either one string for all groups or a mapping with one prompt per group. Supply domain policy here when the baseline needs it.
        provenance: Optional benchmark-specific metadata keyed by group, copied into its records alongside resolved experiment settings.
        conversation_mode: AgentFlow's public dialogue selection at each node attempt. The baseline always uses its complete continuous conversation.
        max_retries: Extra fresh attempts for execution/scoring failures, never for a completed zero score. Retrying requires one case per factory; independent trials are not retries.
        progress_interval: Seconds between console progress reports; progress.json also updates at every attempt transition.
        metrics: Numeric score-component names to include in progress reports; their meaning remains benchmark-owned.

    Returns:
        Ordered terminal records in summary.json, with all attempts saved separately under agent/group/job_N/attempt_N. first_attempt_summary.json preserves the first-attempt results. progress.json includes every job, including construction failures without evaluator records.

    Raises:
        ValueError: Groups, architectures, limits, the required agent model, or graphs are invalid.
        FileExistsError: An experiment summary or destination case directory already exists.
        Exception: Model setup, benchmark construction, or persistence fails; clients close and earlier artifacts remain available.
    """
    if not groups or any(not factories or any(not callable(factory) for factory in factories) for factories in groups.values()):
        raise ValueError("Supply nonempty groups of benchmark constructors.")
    for name in groups:
        if not name or name in {".", ".."} or name.endswith((".", " ")) or any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name) or PureWindowsPath(name).is_reserved():
            raise ValueError("Group names must be plain, portable directory names.")
    if not agents or len(set(agents)) != len(agents) or set(agents) - {"agentflow", "baseline"}:
        raise ValueError("Select distinct agentflow/baseline architectures.")
    if workers < 1 or max_steps < 1 or max_retries < 0 or progress_interval <= 0:
        raise ValueError("Worker, step, and progress limits must be positive; retries cannot be negative.")
    if conversation_mode not in {"latest", "full"}:
        raise ValueError("Conversation mode must be latest or full.")
    if "baseline" in agents and isinstance(baseline_prompt, Mapping):
        if any(name not in baseline_prompt or not isinstance(baseline_prompt[name], str) for name in groups):
            raise ValueError("Supply a baseline system prompt for every group.")
    if "agent" not in provider.model_ids:
        raise ValueError("Experiments require an agent model.")
    graphs = graphs or {}
    if "agentflow" in agents and any(name not in graphs for name in groups):
        raise ValueError("Supply a loaded graph for every AgentFlow group.")
    output_dir = output_dir.resolve()
    if any((output_dir / name).exists() for name in ("summary.json", "progress.json")):
        raise FileExistsError("The experiment summary or progress already exists.")
    output_dir.mkdir(parents=True, exist_ok=True)
    jobs = [{"agent": agent, "group": name, "job": index, "state": "pending", "attempts": []}
            for agent in agents for name, factories in groups.items() for index in range(len(factories))]
    progress = {"phase": "running", "started_at": datetime.now(timezone.utc).isoformat(), "workers": workers, "jobs": jobs}
    lock = Lock()
    terminal, first, exceptions = {}, {}, {}

    def publish() -> None:
        """Publish an atomic progress snapshot while holding the run lock."""
        progress["updated_at"] = datetime.now(timezone.utc).isoformat()
        temporary = output_dir / "progress.tmp"
        temporary.write_text(json.dumps(progress, indent=2) + "\n", encoding="utf-8")
        temporary.replace(output_dir / "progress.json")

    def execute(position: int) -> None:
        """Save each fresh attempt before retrying, keeping clients worker-owned."""
        job = jobs[position]
        agent_name, name, index = job["agent"], job["group"], job["job"]
        prompt = (baseline_prompt[name] if isinstance(baseline_prompt, Mapping) else baseline_prompt) if agent_name == "baseline" else None
        for attempt in range(1, max_retries + 2):
            folder = output_dir / agent_name / name / f"job_{index}" / f"attempt_{attempt}"
            store = folder / "workspaces"
            if os.name == "nt":
                store = Path("\\\\?\\" + str(store))
            info = {"attempt": attempt, "state": "running", "started_at": datetime.now(timezone.utc).isoformat()}
            with lock:
                job.update(state="running")
                job["attempts"].append(info)
                publish()
            started = perf_counter()
            error = None
            try:
                with provider.open() as models:
                    benchmark = groups[name][index](models)
                    if max_retries and len(list(benchmark.cases())) != 1:
                        raise ValueError("Retries require one case per benchmark factory.")
                    agent = AgentFlow(
                        graphs[name], model=models["agent"], model_id=provider.model_ids["agent"],
                        profile_key=provider.profile_key, workspace_store_root=store,
                        conversation_mode=conversation_mode,
                    ) if agent_name == "agentflow" else BaselineDeepAgent(
                        models["agent"], system_prompt=prompt, max_steps=max_steps,
                    )
                    run_result = asyncio.run(benchmark.evaluate(agent))
                failed = any(report.status != "completed" or result.diagnostics.get("exception_type")
                             or any(key.endswith("_error") for key in result.diagnostics)
                             for report, result in zip(run_result.agent_reports, run_result.benchmark_results, strict=True))
            except Exception as caught:
                error, failed, run_result = caught, True, None
            details = {**(provenance or {}).get(name, {}), **provider.provenance,
                       "agent": agent_name, "group": name, "workers": workers,
                       "attempt": attempt, "max_retries": max_retries, "duration_seconds": perf_counter() - started,
                       "max_steps": max_steps if agent_name == "baseline" else None,
                       "baseline_prompt": prompt if agent_name == "baseline" else None,
                       "conversation_mode": conversation_mode if agent_name == "agentflow" else None,
                       "graph_package": str(graphs[name].package_root) if agent_name == "agentflow" else None}
            # Persistence failures propagate: retrying cannot repair unwritable artifacts.
            rows = save_run_results(run_result, folder, details) if run_result is not None else []
            if error:
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "failure.json").write_text(json.dumps({"exception_type": type(error).__name__, **details}), encoding="utf-8")
            outcomes = [{key: row[key] for key in ("native_ids", "status", "score", "result")} |
                        {"metrics": {key: row["score_components"].get(key) for key in metrics}} for row in rows]
            retry = failed and attempt <= max_retries
            with lock:
                info.update(state="finished", finished_at=datetime.now(timezone.utc).isoformat(), failed=bool(failed), outcomes=outcomes)
                if error:
                    info["exception_type"] = type(error).__name__
                job.update(state="retrying" if retry else "finished", failed=bool(failed))
                if attempt == 1:
                    first[position] = rows
                    (output_dir / "first_attempt_summary.json").write_text(json.dumps([row for p in sorted(first) for row in first[p]], indent=2), encoding="utf-8")
                if not retry:
                    terminal[position] = rows
                    if error:
                        exceptions[position] = error
                    save_summary([row for p in sorted(terminal) for row in terminal[p]], output_dir)
                publish()
                identities = [row["native_ids"].get("index", row["native_ids"].get("task_id")) for row in rows]
                print(f"{agent_name}/{name} job {index} {identities} attempt {attempt}: failed={bool(failed)} scores={[row['score'] for row in rows]} retry={retry}", flush=True)
            if not retry:
                return

    publish()
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            # Interleave groups while keeping persisted results in the caller's order.
            pending = {pool.submit(execute, p) for p in sorted(range(len(jobs)), key=lambda p: jobs[p]["job"])}
            next_report = perf_counter() + progress_interval
            while pending:
                done, pending = wait(pending, timeout=max(0, next_report - perf_counter()), return_when=FIRST_COMPLETED)
                for future in done:
                    future.result()
                if perf_counter() >= next_report:
                    with lock:
                        print(format_progress(progress), flush=True)
                    next_report = perf_counter() + progress_interval
        progress["phase"] = "failed" if exceptions else "finished"
    except BaseException:
        progress["phase"] = "interrupted"
        raise
    finally:
        progress["finished_at"] = datetime.now(timezone.utc).isoformat()
        publish()
    print(format_progress(progress), flush=True)
    if exceptions:
        raise RuntimeError(f"{len(exceptions)} jobs ended with runner errors; inspect progress.json and failure.json.") from next(iter(exceptions.values()))
    return [row for p in sorted(terminal) for row in terminal[p]]


def format_progress(progress: Mapping[str, Any]) -> str:
    """Show job counts, active identities, and average scores over finished outcomes."""
    lines = [f"Batch {progress['phase']}: {sum(j['state'] == 'finished' for j in progress['jobs'])}/{len(progress['jobs'])} jobs finished."]
    for agent, name in dict.fromkeys((j["agent"], j["group"]) for j in progress["jobs"]):
        jobs = [j for j in progress["jobs"] if (j["agent"], j["group"]) == (agent, name)]
        finished = [j for j in jobs if j["state"] == "finished"]
        rows = [r for j in finished for r in j["attempts"][-1]["outcomes"]]
        averages = {"score": [r["score"] for r in rows]}
        for row in rows:
            for key, value in row["metrics"].items():
                if isinstance(value, (int, float)):
                    averages.setdefault(key, []).append(value)
        scores = ", ".join(f"{key}={sum(values) / len(values):.2%} (n={len(values)})" for key, values in averages.items() if values)
        active = [f"{j['job']} (attempt {len(j['attempts'])})" for j in jobs if j["state"] == "running"]
        lines.append(f"{agent}/{name}: {len(finished)}/{len(jobs)} finished, {sum(not j['failed'] for j in finished)} without execution errors; {scores}; active jobs: {', '.join(active) or 'none'}")
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """Run a selected integration from CLI flags or a flat TOML config; flags override config."""
    preliminary = argparse.ArgumentParser(add_help=False)
    preliminary.add_argument("--config", type=Path)
    preliminary.add_argument("--status", type=Path)
    selected, remaining = preliminary.parse_known_args(argv)
    if selected.status:
        if not (selected.status / "progress.json").exists() and (selected.status / "run_settings.json").exists():
            failed = (selected.status / "preflight_failure.json").exists()
            print("Preflight failed; inspect preflight_failure.json." if failed else "Preflight in progress; no task outcomes yet.")
            return 2 if failed else 0
        print(format_progress(json.loads((selected.status / "progress.json").read_text(encoding="utf-8"))))
        return 0
    parser = argparse.ArgumentParser(description=__doc__, parents=[preliminary])
    parser.add_argument("--benchmark", choices=("tau2",), default="tau2")
    parser.add_argument("--provider", choices=("codex", "aws", "openrouter"))
    parser.add_argument("--model-config", type=Path)
    for role in ("agent", "simulator", "judge"):
        parser.add_argument(f"--{role}-model")
    parser.add_argument("--reasoning-effort")
    parser.add_argument("--agents", nargs="+", choices=("agentflow", "baseline"), default=["agentflow"])
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--max-retries", type=int, default=2)
    parser.add_argument("--progress-interval", type=float, default=120)
    parser.add_argument("--max-steps", type=int, default=200, help="Baseline step budget; AgentFlow uses its existing executor limit.")
    parser.add_argument("--conversation-mode", choices=("full", "latest"), default="full")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="Validate and print resolved selection without clients or writes.")
    # CLI selection is the only integration import. run() remains benchmark-independent.
    from benchmark.integrations.tau2 import experiments as integration
    integration.add_cli_arguments(parser)
    defaults = []
    if selected.config:
        config = tomllib.loads(selected.config.read_text(encoding="utf-8"))
        allowed = {a.dest: a for a in parser._actions if a.dest not in {"config", "status", "help"}}
        for key, value in config.items():
            if key not in allowed:
                parser.error(f"Unknown config key: {key}")
            flag = "--" + key.replace("_", "-")
            if flag in remaining or (key == "task_ids" and "--task-indices" in remaining) or (key == "task_indices" and "--task-ids" in remaining):
                continue
            if isinstance(value, bool):
                if not isinstance(allowed[key], argparse._StoreTrueAction):
                    parser.error(f"{key} does not accept a boolean")
                if value:
                    defaults.append(flag)
            else:
                defaults.extend([flag, *(str(v) for v in value)] if isinstance(value, list) else [flag, str(value)])
    args = parser.parse_args([*defaults, *remaining])
    if args.workers < 1 or args.max_steps < 1 or args.max_retries < 0 or args.progress_interval <= 0:
        parser.error("Limits must be positive; retries cannot be negative.")
    overrides = {role: getattr(args, f"{role}_model") for role in ("agent", "simulator", "judge") if getattr(args, f"{role}_model")}
    provider = ModelProvider(args.provider, model_ids=overrides, reasoning_effort=args.reasoning_effort,
                             **({"config_path": args.model_config} if args.model_config else {}))
    configs, graphs, prompts = integration.select_cli(args)
    settings = {**{key: str(value) if isinstance(value, Path) else value for key, value in vars(args).items()},
                **provider.provenance, "tasks": {c.domain: list(c.task_ids) for c in configs}}
    settings["config"] = str(selected.config) if selected.config else None
    print(json.dumps(settings, indent=2), flush=True)
    if args.dry_run:
        return 0
    from evaluator import create_eval_run_dir
    output = args.output_dir.resolve() if args.output_dir else create_eval_run_dir(args.benchmark)
    if args.output_dir:
        output.mkdir(parents=True, exist_ok=False)
    (output / "run_settings.json").write_text(json.dumps(settings, indent=2), encoding="utf-8")
    print(f"Saving experiment to {output}", flush=True)
    try:
        groups, provenance = integration.prepare(configs, provider, output)
    except Exception as error:
        (output / "preflight_failure.json").write_text(json.dumps({"exception_type": type(error).__name__}), encoding="utf-8")
        raise
    if "agentflow" in args.agents:
        for details in provenance.values():
            details["node_recursion_limit"] = args.expected_node_limit
    run(groups, provider, output, graphs=graphs, baseline_prompt=prompts, provenance=provenance,
        agents=args.agents, workers=args.workers, max_steps=args.max_steps, conversation_mode=args.conversation_mode,
        max_retries=args.max_retries, progress_interval=args.progress_interval,
        metrics=("environment_reward", "action_reward"))
    progress = json.loads((output / "progress.json").read_text(encoding="utf-8"))
    return 2 if any(job["failed"] for job in progress["jobs"]) else 0


if __name__ == "__main__":
    sys.exit(main())
