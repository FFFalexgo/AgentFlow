"""Run native tasks through AgentFlow's ordinary benchmark and graph loader."""

import json
import os
import subprocess
from collections import defaultdict
from functools import partial
from pathlib import Path
from typing import Any, ClassVar

from evaluator import Benchmark, BenchmarkResult, EvaluationGroup, Evaluator

from .native_case import Episode, NativeCase, ScheduledConfig
from .native_report import write_report


class ScheduledBenchmark(Benchmark):
    """Keep native attempt identity separate from the runner's local execution ID."""

    case_type: ClassVar[type[NativeCase]]

    def __init__(self, runner: "ScheduledEvaluator", episode: Episode, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.runner = runner
        self.episode = episode

    @staticmethod
    def command(python: Path, root: Path) -> dict:
        """Return the registered benchmark's isolated worker command."""
        raise NotImplementedError

    def cases(self) -> tuple[Episode]:
        """Return the independently initialized task for this job."""
        return (self.episode,)

    def task_id(self, case: Episode) -> str:
        """Use the opaque handle in the actor's workspace."""
        return case.execution_id

    def native_ids(self, case: Episode) -> dict:
        """Preserve native IDs and trial numbers only in evaluation records."""
        return {"native_task": case.task_id, "trial": case.trial, "schedule_id": case.execution_id}

    def prepare_case(self, case: Episode) -> NativeCase:
        """Use a fresh trace directory for every scheduled attempt."""
        cfg = self.runner.config
        trace = self.runner.output_dir / "restricted" / case.execution_id
        command = self.command(cfg.interpreter, cfg.dataset_root)
        return self.case_type(cfg, case, trace, command, self.runner.settings["models"]["agent"]["model_id"])

    def finalize_result(
        self, case: Episode, prepared: NativeCase | None, result: BenchmarkResult,
    ) -> BenchmarkResult:
        """Preserve an unavailable native score even when AgentFlow records a failed job as zero."""
        outcome = dict(prepared.outcome) if prepared and prepared.outcome else {
            "termination": "no_native_verdict", "checks": {}, "error_kind": None,
            "native_score": None, "usage": [],
        }
        if prepared and prepared.failure:
            outcome["error_kind"] = outcome["error_kind"] or prepared.failure
        if not outcome["error_kind"] and (result.diagnostics.get("phase") or "passed" not in outcome):
            phase = result.diagnostics.get("phase")
            outcome["error_kind"] = "infra_error" if phase == "preparation" else "controller_failed"
        if outcome["error_kind"]:
            outcome["passed"] = False if outcome["error_kind"] in {"controller_failed", "invalid_output"} else None
        usage = self.provider_session.usage
        if usage:
            outcome["usage"] = [*outcome["usage"], {
                "role": "actor", "tokens": usage, "latency_seconds": usage["call_latency_ms"] / 1000,
            }]
        return result.model_copy(update={"diagnostics": {**result.diagnostics, "native": outcome}})


def verify_revision(root: Path, revision: str) -> None:
    """Validate only the native dataset and harness checkout."""
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if head != revision:
        raise ValueError("Unexpected checkout revision")
    if subprocess.check_output(
        ["git", "status", "--porcelain", "--", "src", "data", "benchmark", "pyproject.toml", "uv.lock"],
        cwd=root,
    ):
        raise ValueError("Modified native harness or snapshot")


class ScheduledEvaluator(Evaluator):
    """Select native tasks, run independent trials and report their outcomes."""

    dataset: ClassVar[str]
    revision: ClassVar[str]
    judge_prompt: ClassVar[str | None] = None
    config: ScheduledConfig
    selected: list[Episode]

    def prepare_groups(self, benchmark: type[ScheduledBenchmark]) -> dict[str, EvaluationGroup]:
        """Use native source order for indices and bind one graph per selected domain."""
        cfg = self.config
        verify_revision(cfg.dataset_root, self.revision)
        raw = subprocess.check_output(
            **benchmark.command(cfg.interpreter, cfg.dataset_root),
            input=json.dumps({"dataset": self.dataset}), timeout=180,
        )
        tasks = json.loads(raw)["tasks"]
        ids = list(tasks)
        if cfg.task_indices:
            if max(cfg.task_indices) >= len(ids):
                raise ValueError("Task index outside the native inventory")
            ids = [ids[i] for i in cfg.task_indices]
        elif cfg.task_ids:
            if unknown := set(cfg.task_ids) - tasks.keys():
                raise ValueError(f"Unknown native task IDs: {sorted(unknown)}")
            ids = list(cfg.task_ids)
        groups = defaultdict(list)
        for index, task_id in enumerate(ids):
            task = tasks[task_id]
            for trial in range(1, cfg.num_trials + 1):
                groups[task["domain"]].append(Episode(
                    execution_id=f"e{index * cfg.num_trials + trial:06d}",
                    task_id=task_id, scope_id=task["domain"], trial=trial, required=task["required"],
                ))
        self.selected = [episode for group in groups.values() for episode in group]
        return {
            domain: EvaluationGroup(
                task_ids=tuple(item.task_id for item in items),
                factories=[partial(benchmark, self, item) for item in items],
                provenance={"domain": domain, "source_revision": self.revision},
            )
            for domain, items in groups.items()
        }

    def validate(self) -> dict[str, Any]:
        """Record the native scorer and judge versions with the selected models."""
        settings = super().validate()
        settings.update(scorer_version=self.revision, judge_prompt=self.judge_prompt or self.revision)
        return settings

    def preflight(self) -> None:
        """Keep the private grading criteria once per run, outside individual jobs."""
        tasks = [item.model_dump(mode="json") for item in self.selected]
        (self.output_dir / "trials.json").write_text(json.dumps(tasks, indent=2), encoding="utf-8")

    def run(self) -> list[dict[str, Any]]:
        """Require explicit live activation before any provider can be called."""
        if not self.config.live:
            raise ValueError("Live execution requires live=true")
        if not os.environ.get("OPENAI_API_KEY"):
            raise ValueError("Native roles require OPENAI_API_KEY")
        try:
            return super().run()
        finally:
            if self.output_dir and (self.output_dir / "summary.json").is_file():
                write_report(self.output_dir)
