"""Select a registered Evaluator and run its validated TOML configuration."""

import argparse
import json
import math
import sys
import tomllib
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from time import perf_counter
from typing import Any

from evaluator.evaluator import Evaluator
from evaluator.registry import DEFAULT_REGISTRY, load_registry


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


def run_with_progress(evaluator: Evaluator, *, progress_interval: float = 120) -> list[dict[str, Any]]:
    """Run the evaluator while the CLI reports its saved progress and completed attempts.

    Poll atomic progress.json snapshots at intervals of one second or less. Print each finished attempt once and aggregate progress at the configured interval and completion. The evaluator remains silent and owns all execution, state, and artifact writes; its exceptions propagate to the CLI.
    """
    shown = set()
    announced = False
    next_report = perf_counter() + progress_interval
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(evaluator.run)
        while True:
            done, _ = wait([future], timeout=min(1.0, progress_interval))
            output = evaluator.output_dir
            if output is not None:
                if not announced:
                    print(f"Saving experiment to {output}", flush=True)
                    announced = True
                if (output / "progress.json").exists():
                    progress = json.loads((output / "progress.json").read_text(encoding="utf-8"))
                    for job in progress["jobs"]:
                        for attempt in job["attempts"]:
                            key = (job["agent"], job["group"], job["job"], attempt["attempt"])
                            if attempt["state"] != "finished" or key in shown:
                                continue
                            shown.add(key)
                            rows = attempt["outcomes"]
                            ids = [row["native_ids"].get("index", row["native_ids"].get("task_id")) for row in rows]
                            retry = attempt["failed"] and attempt["attempt"] <= evaluator.config.max_retries
                            print(f"{job['agent']}/{job['group']} job {job['job']} {ids} attempt {attempt['attempt']}: failed={attempt['failed']} scores={[row['score'] for row in rows]} retry={retry}", flush=True)
                    if done or perf_counter() >= next_report:
                        print(format_progress(progress), flush=True)
                        next_report = perf_counter() + progress_interval
            if done:
                return future.result()


def main(argv: Sequence[str] | None = None) -> int:
    """Load one class, validate its settings, and delegate the experiment lifecycle.

    --set accepts TOML assignments, including dotted model keys. Assignments override the config file in order; changing task_ids/task_indices clears the other selection. Execution settings are validated by the registered Evaluator; console reporting options belong to this CLI.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--benchmark", help="Registered name; overrides the config selection.")
    parser.add_argument("--registry", type=Path, help="User-owned TOML registry.")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=TOML", help='Override a setting, e.g. workers=5 or models.agent="model-id".')
    parser.add_argument("--dry-run", action="store_true", help="Validate selections and graphs without clients or writes.")
    parser.add_argument("--list-benchmarks", action="store_true")
    parser.add_argument("--status", type=Path, help="Read saved progress without loading an integration.")
    parser.add_argument("--progress-interval", type=float, default=120, metavar="SECONDS", help="Seconds between console progress summaries (default: 120); CLI only.")
    args = parser.parse_args(argv)
    if not math.isfinite(args.progress_interval) or args.progress_interval <= 0:
        parser.error("--progress-interval must be a positive finite number of seconds.")
    if args.status:
        if not (args.status / "progress.json").exists() and (args.status / "run_settings.json").exists():
            failed = (args.status / "preflight_failure.json").exists()
            print("Preflight failed; inspect preflight_failure.json." if failed else "Preflight in progress; no task outcomes yet.")
            return 2 if failed else 0
        print(format_progress(json.loads((args.status / "progress.json").read_text(encoding="utf-8"))))
        return 0
    try:
        config = tomllib.loads(args.config.read_text(encoding="utf-8")) if args.config else {}
        for assignment in args.set:
            update = tomllib.loads(assignment)
            if len(update) != 1:
                raise ValueError("Each --set must supply one TOML setting.")
            for key, value in update.items():
                if key in {"task_ids", "task_indices"}:
                    config.pop("task_indices" if key == "task_ids" else "task_ids", None)
                config[key] = {**config.get(key, {}), **value} if isinstance(value, dict) else value
        configured_registry = config.pop("registry", DEFAULT_REGISTRY)
        registry_path = Path(args.registry or configured_registry).resolve()
        registry = load_registry(registry_path)
        if args.list_benchmarks:
            print(json.dumps({name: entry.evaluator for name, entry in registry.items()}, indent=2))
            return 0
        name = args.benchmark or config.get("benchmark")
        if name not in registry:
            raise ValueError(f"Select a registered benchmark; available names: {', '.join(registry)}.")
        config["benchmark"] = name
        evaluator = registry[name].load()(config)
        settings = evaluator.validate()
    except ValueError as error:
        parser.error(str(error))
    settings.update(registry=str(registry_path), config=str(args.config.resolve()) if args.config else None)
    print(json.dumps(settings, indent=2), flush=True)
    if args.dry_run:
        return 0
    run_with_progress(evaluator, progress_interval=args.progress_interval)
    return 2 if any(job["failed"] for job in evaluator.progress["jobs"]) else 0


if __name__ == "__main__":
    sys.exit(main())
