"""Select a registered Evaluator and run its validated TOML configuration."""

import argparse
import json
import logging
import math
import sys
import tomllib
import warnings
from collections import OrderedDict
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Any

from rich.console import Console, Group
from rich.live import Live
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.text import Text

from evaluator.evaluator import Evaluator, current_runtime_event_context
from evaluator.registry import DEFAULT_REGISTRY, load_registry


def format_progress(progress: Mapping[str, Any]) -> str:
    """Show job counts, active identities, and average scores over finished outcomes."""
    lines = [f"Batch {progress['phase']}: {sum(j['state'] == 'finished' for j in progress['jobs'])}/{len(progress['jobs'])} tasks finished."]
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
        active = [f"{j.get('task_id', j['job'])} (attempt {len(j['attempts'])})" for j in jobs if j["state"] == "running"]
        lines.append(f"{agent}/{name}: {len(finished)}/{len(jobs)} finished, {sum(not j['failed'] for j in finished)} without execution errors; {scores}; active tasks: {', '.join(active) or 'none'}")
    return "\n".join(lines)


def _task_fields(job: Mapping[str, Any]) -> tuple[str, str, int]:
    """Return the status, terminal score, and completed work for one task."""

    state = job["state"]
    attempts = job["attempts"]
    if state == "finished":
        outcomes = attempts[-1].get("outcomes", []) if attempts else []
        scores = [
            outcome["score"]
            for outcome in outcomes
            if isinstance(outcome.get("score"), (int, float))
        ]
        score = f"score={sum(scores) / len(scores):.2%}" if scores else "score=n/a"
        return ("failed" if job.get("failed") else "completed"), score, 1
    if state == "pending":
        return "waiting", "", 0
    attempt = len(attempts)
    status = (
        f"retrying after attempt {attempt}"
        if state == "retrying"
        else f"running attempt {attempt}"
    )
    return status, "", 0


def _batch_fields(progress: Mapping[str, Any]) -> tuple[int, str]:
    """Return completed job count and the current aggregate status."""

    jobs = progress["jobs"]
    completed = sum(job["state"] == "finished" for job in jobs)
    running = sum(job["state"] == "running" for job in jobs)
    retrying = sum(job["state"] == "retrying" for job in jobs)
    waiting = sum(job["state"] == "pending" for job in jobs)
    failed = sum(
        job["state"] == "finished" and bool(job.get("failed"))
        for job in jobs
    )
    outcomes = [
        outcome
        for job in jobs
        if job["state"] == "finished" and job["attempts"]
        for outcome in job["attempts"][-1].get("outcomes", [])
    ]
    scores = [
        outcome["score"]
        for outcome in outcomes
        if isinstance(outcome.get("score"), (int, float))
    ]
    fields = []
    for label, count in (
        ("running", running),
        ("retrying", retrying),
        ("waiting", waiting),
        ("failed", failed),
    ):
        if count:
            fields.append(f"{label}={count}")
    if scores:
        fields.append(f"score={sum(scores) / len(scores):.2%}")
    if not fields:
        fields.append("idle")
    return completed, " | ".join(fields)


class ProgressDisplay:
    """Render a live event panel, one evaluator bar, and one status row."""

    def __init__(self) -> None:
        self.console = Console(stderr=True)
        self.live = self.console.is_terminal
        self._shown: set[tuple[str, str, int]] = set()
        self._progress = Progress(
            SpinnerColumn(finished_text="[green]done[/green]"),
            TextColumn("[bold]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TaskProgressColumn(),
            TimeElapsedColumn(),
            console=self.console,
            auto_refresh=False,
        )
        self._task_id: TaskID | None = None
        self._status = Text("Status: waiting for task outcomes", style="cyan")
        self._live: Live | None = None
        self._latest_completion = "waiting for task outcomes"
        self._events: OrderedDict[
            tuple[str, str, str, str],
            tuple[str, int],
        ] = OrderedDict()
        self._event_lock = Lock()

    def show_event(
        self,
        message: str,
        level: str = "WARNING",
        *,
        source: str = "runtime",
        context: str | None = None,
    ) -> None:
        """Add or increment one in-memory runtime event."""

        normalized = " ".join(message.split())
        if normalized:
            with self._event_lock:
                key = (
                    level.upper(),
                    context or current_runtime_event_context(),
                    source,
                    normalized,
                )
                _, count = self._events.pop(key, ("", 0))
                self._events[key] = (
                    datetime.now().strftime("%H:%M:%S"),
                    count + 1,
                )
                while len(self._events) > 8:
                    self._events.popitem(last=False)
        if self._live is not None:
            self._live.update(self._render(), refresh=True)

    def _render(self) -> Group:
        """Build the current Rich layout from bounded in-memory state."""

        with self._event_lock:
            events = list(self._events.items())
        if events:
            lines = []
            styles = {
                "DEBUG": "dim",
                "INFO": "blue",
                "WARNING": "yellow",
                "ERROR": "red",
                "CRITICAL": "bold red",
            }
            for (level, context, source, message), (timestamp, count) in events:
                line = Text()
                line.append(f"{timestamp} ", style="dim")
                line.append(f"{level:<8}", style=styles.get(level, "yellow"))
                line.append(f" [{context}] ", style="bold")
                line.append(f"{source}: ", style="dim")
                line.append(message)
                if count > 1:
                    line.append(f" (x{count})", style="bold yellow")
                lines.append(line)
            event_content = Group(*lines)
        else:
            event_content = Text("No runtime warnings.", style="dim")
        return Group(
            Panel(
                event_content,
                title="Runtime events",
                border_style="yellow",
                padding=(0, 1),
            ),
            self._progress,
            self._status,
        )

    def _start(self, total: int) -> None:
        """Start Rich's live display for the resolved evaluator job count."""

        self._task_id = self._progress.add_task("Evaluator", total=total)
        self._live = Live(
            self._render(),
            console=self.console,
            refresh_per_second=4,
            redirect_stdout=True,
            redirect_stderr=True,
            transient=False,
        )
        self._live.start()

    def update(self, progress: Mapping[str, Any]) -> None:
        """Render the latest task states without repeating completed log rows."""

        jobs = progress["jobs"]
        if self.live:
            if self._live is None:
                self._start(len(jobs))
            for job in jobs:
                key = (job["agent"], job["group"], job["job"])
                if job["state"] == "finished" and key not in self._shown:
                    self._shown.add(key)
                    identity = f"{job['agent']}/{job['group']}/{job.get('task_id', job['job'])}"
                    status, score, _ = _task_fields(job)
                    self._latest_completion = " | ".join(
                        value
                        for value in (f"{identity} {status}", score)
                        if value
                    )
            completed, status = _batch_fields(progress)
            if self._task_id is None:
                raise RuntimeError("Rich progress task was not initialized.")
            self._progress.update(
                self._task_id,
                completed=completed,
                refresh=False,
            )
            self._status = Text(
                f"Status: {status} | latest={self._latest_completion}",
                style="cyan",
            )
            self._live.update(self._render(), refresh=True)
            return
        for job in jobs:
            key = (job["agent"], job["group"], job["job"])
            if job["state"] == "finished" and key not in self._shown:
                self._shown.add(key)
                identity = f"{job['agent']}/{job['group']}/{job.get('task_id', job['job'])}"
                status, score, _ = _task_fields(job)
                print(f"{identity} {status} | {score}", flush=True)

    def stop(self) -> None:
        """Stop Rich's live display, leaving its final state visible."""

        if self._live is not None:
            self._live.update(self._render(), refresh=True)
            self._live.stop()
            self._live = None


class _ProgressEventHandler(logging.Handler):
    """Send warning-level log records to the Rich event panel."""

    def __init__(self, display: ProgressDisplay) -> None:
        super().__init__(logging.WARNING)
        self.display = display

    def emit(self, record: logging.LogRecord) -> None:
        self.display.show_event(
            record.getMessage(),
            record.levelname,
            source=record.name.rsplit(".", 1)[-1],
        )


@contextmanager
def _route_runtime_events(display: ProgressDisplay) -> Iterator[None]:
    """Route warnings and console warning logs to the in-place status line."""

    if not display.live:
        yield
        return

    root = logging.getLogger()
    handler = _ProgressEventHandler(display)
    console_handlers = [
        existing
        for existing in root.handlers
        if (
            isinstance(existing, logging.StreamHandler)
            and not isinstance(existing, logging.FileHandler)
            and getattr(existing, "stream", None) in {sys.stdout, sys.stderr}
        )
    ]
    previous_level = root.level
    previous_showwarning = warnings.showwarning

    def showwarning(
        message,
        category,
        filename,
        lineno,
        file=None,
        line=None,
    ):
        display.show_event(
            str(message),
            "WARNING",
            source=category.__name__,
        )

    for existing in console_handlers:
        root.removeHandler(existing)
    root.addHandler(handler)
    if root.getEffectiveLevel() > logging.WARNING:
        root.setLevel(logging.WARNING)
    warnings.showwarning = showwarning
    try:
        yield
    finally:
        warnings.showwarning = previous_showwarning
        root.removeHandler(handler)
        for existing in console_handlers:
            root.addHandler(existing)
        root.setLevel(previous_level)


def run_with_progress(evaluator: Evaluator, *, progress_interval: float = 120) -> list[dict[str, Any]]:
    """Run the evaluator while the CLI reports its saved task progress.

    Poll atomic progress.json snapshots. Interactive terminals update one overall bar and a persistent status line in place; redirected output prints one final row per task. Aggregate progress is printed at the configured interval for redirected output and once at completion. The evaluator remains silent and owns all execution, state, and artifact writes; its exceptions propagate to the CLI.
    """
    announced = False
    display = ProgressDisplay()
    next_report = perf_counter() + progress_interval
    final_progress = None
    try:
        with _route_runtime_events(display):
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
                            display.update(progress)
                            if done:
                                final_progress = progress
                            elif not display.live and perf_counter() >= next_report:
                                print(format_progress(progress), flush=True)
                                next_report = perf_counter() + progress_interval
                    if done:
                        return future.result()
    finally:
        display.stop()
        if final_progress is not None:
            print(format_progress(final_progress), flush=True)


def main(argv: Sequence[str] | None = None) -> int:
    """Load one class, validate its settings, and delegate the experiment lifecycle.

    --set accepts TOML assignments, including dotted model keys. Assignments override the config file in order; changing task_ids/task_indices clears the other selection. An openrouter table belongs to ModelProvider and makes this file the provider_config path. Routing must be edited in that file, not overridden with --set. Execution settings are validated by the registered Evaluator; console reporting options belong to this CLI.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--benchmark", help="Registered name; overrides the config selection.")
    parser.add_argument("--registry", type=Path, help="User-owned TOML registry.")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=TOML", help='Override a setting, e.g. workers=5 or models.agent="model-id".')
    parser.add_argument("--dry-run", action="store_true", help="Validate selections and graphs without clients or writes.")
    parser.add_argument("--list-benchmarks", action="store_true")
    parser.add_argument("--status", type=Path, help="Read saved progress without loading an integration.")
    parser.add_argument("--progress-interval", type=float, default=120, metavar="SECONDS", help="Seconds between redirected-output progress summaries (default: 120); CLI only.")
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
                if key == "openrouter":
                    raise ValueError("Edit OpenRouter model routing in the provider configuration file, not with --set.")
                if key in {"task_ids", "task_indices"}:
                    config.pop("task_indices" if key == "task_ids" else "task_ids", None)
                config[key] = {**config.get(key, {}), **value} if isinstance(value, dict) else value
        if "openrouter" in config:
            provider_path = args.config.resolve()
            configured_provider_path = config.get("provider_config", provider_path)
            if not isinstance(configured_provider_path, (str, Path)):
                raise ValueError("provider_config must be a file path.")
            if Path(configured_provider_path).resolve() != provider_path:
                raise ValueError("A benchmark file with OpenRouter model routing must also be its provider_config file.")
            config.pop("openrouter")
            config["provider_config"] = provider_path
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
