"""Bind frozen task schedules to AgentFlow's standard evaluation lifecycle."""

import json
import os
import subprocess
from functools import partial
from importlib.util import find_spec
from pathlib import Path
from typing import Any, ClassVar, Literal

from evaluator import Benchmark, BenchmarkResult, EvaluationGroup, Evaluator, EvaluatorConfig
from pydantic import Field

from .exchange import Batch, Episode, Result
from .native_case import NativeCase


class ScheduledConfig(EvaluatorConfig):
    """The exported schedule owns the selection, trials and replacement policy."""

    manifest: Path
    dataset_root: Path
    python: Path | None = None
    output_dir: Path
    provider_config: Path = Path(__file__).resolve().parents[1] / "configs/native_actor.toml"
    agents: tuple[Literal["agentflow"]] = ("agentflow",)
    num_trials: Literal[1] = 1
    max_retries: Literal[0] = 0
    task_ids: None = None
    task_indices: None = None
    retriever: str | None = None
    attempt: int = Field(default=1, ge=1)
    live: bool = False
    retry_results: list[Path] = Field(default_factory=list)
    replacement_reason: str | None = Field(default=None, max_length=1000)


class ScheduledBenchmark(Benchmark):
    """Keep native attempt identity separate from the runner's local execution ID."""

    case_type: ClassVar[type[NativeCase]]

    def __init__(self, batch: Batch, episode: Episode, config: ScheduledConfig, **kwargs: Any):
        super().__init__(**kwargs)
        self.batch = batch
        self.episode = episode
        self.config = config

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
        cfg = self.config
        trace = cfg.output_dir / "restricted" / case.execution_id / str(cfg.attempt)
        return self.case_type(self.batch, case, trace, self.command(cfg.python, cfg.dataset_root))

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
        usage = self.provider_session.usage
        if usage:
            outcome["usage"] = [*outcome["usage"], {
                "role": "actor", "tokens": usage, "latency_seconds": usage["call_latency_ms"] / 1000,
            }]
        return result.model_copy(update={"diagnostics": {**result.diagnostics, "native": outcome}})


def verify_revision(root: Path, revision: str, *, native: bool = False) -> None:
    """Reject drift in either checkout and local modifications of pinned native code."""
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if head != revision:
        raise ValueError("Unexpected checkout revision")
    if native and subprocess.check_output(
        ["git", "status", "--porcelain", "--", "src", "data", "benchmark", "pyproject.toml", "uv.lock"],
        cwd=root,
    ):
        raise ValueError("Modified native harness or snapshot")


class ScheduledEvaluator(Evaluator):
    """Use the shared runner for jobs and progress, then export the native verdicts."""

    dataset: ClassVar[str]
    revision: ClassVar[str]
    judge_prompt: ClassVar[str | None] = None
    config: ScheduledConfig

    def validate(self) -> dict[str, Any]:
        """Bind the manifest's model and packages before shared validation."""
        if self.settings:
            return self.settings
        cfg = self.config
        self.batch = Batch(cfg.manifest, cfg.retriever)
        m = self.batch.manifest
        if m.dataset != self.dataset or m.snapshot_id != self.revision:
            raise ValueError("Expected the registered native snapshot")
        self.selected = self.batch.select(cfg.attempt, cfg.retry_results, cfg.replacement_reason)
        if m.method_id != "fixture" and find_spec("openai_codex") is None:
            raise ValueError("Install the AgentFlow codex dependency group for measured runs")
        verify_revision(Path(__file__).resolve().parents[2], m.agentflow_revision)
        verify_revision(cfg.dataset_root, self.revision, native=True)
        models = {"agent": m.roles.actor}
        if (cfg.models and cfg.models != models) or cfg.model_overrides:
            raise ValueError("The exported schedule fixes the actor model and settings")
        if cfg.graph_root and cfg.graph_root.resolve() != self.batch.controllers.resolve():
            raise ValueError("Use the controller packages frozen in the manifest")
        for scope in m.scopes:
            path = self.batch.controllers / scope / "package/overlay.json"
            if path.is_file():
                overlay = json.loads(path.read_bytes())
                if overlay.get("hooks") or any(
                    any(node.get(k) for k in ("hooks", "mcp_tools", "local_tools", "model_profile", "agent_type"))
                    for node in overlay["nodes"].values()
                ):
                    raise ValueError("Bind actor tools and models only at runtime")
        executable = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
        self.config = cfg.model_copy(update={
            "models": models, "graph_root": self.batch.controllers,
            "python": cfg.python or cfg.dataset_root / executable,
        })
        settings = super().validate()
        settings.update(
            dataset=self.dataset, episodes=len(self.selected), manifest_hash=self.batch.digest,
            execution_ids=[item.execution_id for item in self.selected], roles=m.roles.model_dump(),
            retrieval=m.retrieval.implementation, controller_ref=m.controller_ref, scorer_version=self.revision,
        )
        return settings

    def prepare_groups(self, benchmark: type[ScheduledBenchmark]) -> dict[str, EvaluationGroup]:
        """Reconcile every selected task with its native domain before first use."""
        cfg = self.config
        request = {"dataset": self.dataset, "sources": str(self.batch.artifact("sources.jsonl"))}
        raw = subprocess.check_output(
            **benchmark.command(cfg.python, cfg.dataset_root), input=json.dumps(request), timeout=180,
        )
        tasks = json.loads(raw)["tasks"]
        groups = {}
        for scope in self.batch.manifest.scopes:
            selected = [item for item in self.selected if item.scope_id == scope]
            if not selected:
                continue
            if any(tasks.get(item.task_id) != scope for item in selected):
                raise ValueError("Task does not belong to the declared public scope")
            groups[scope] = EvaluationGroup(
                task_ids=tuple(item.task_id for item in selected),
                factories=[partial(benchmark, self.batch, item, cfg) for item in selected],
                provenance={"domain": scope, "source_revision": self.revision},
            )
        return groups

    def _usage(self, episode: Episode, entries: list[dict]) -> list[dict]:
        rows = []
        for entry in entries:
            role = entry["role"]
            tokens = entry["tokens"]
            model = getattr(self.batch.manifest.roles, role)
            prompt = self.judge_prompt if role == "judge" and self.judge_prompt else self.revision
            rows.append({
                "schema_version": 1, "execution_id": episode.execution_id, "role": role,
                "provider": "codex" if role == "actor" else "litellm",
                "requested_model": model, "resolved_model": entry.get("resolved_model"),
                "prompt_version": self.batch.manifest.controller_ref if role == "actor" else prompt,
                "input_tokens": tokens.get("input_tokens", tokens.get("prompt_tokens")),
                "output_tokens": tokens.get("output_tokens", tokens.get("completion_tokens")),
                "latency_seconds": entry.get("latency_seconds"), "cost": entry.get("cost"),
                "cache_hit": entry.get("cache_hit"), "retries": 0,
            })
        return rows

    def export_results(self, rows: list[dict]) -> list[Result]:
        """Publish a schedule-ordered ledger without AgentFlow's private diagnostics."""
        m = self.batch.manifest
        by_id = {row["native_ids"]["schedule_id"]: row for row in rows}
        if len(rows) != len(self.selected) or set(by_id) != {e.execution_id for e in self.selected}:
            raise ValueError("Missing, foreign or duplicate attempt")
        results = []
        for episode in self.selected:
            row = by_id[episode.execution_id]
            diagnostics = row["diagnostics"]["evaluation"]
            outcome = dict(diagnostics["native"])
            if not outcome["error_kind"] and (row["status"] != "completed" or outcome["native_score"] is None):
                error = "infra_error" if diagnostics.get("phase") == "preparation" else "controller_failed"
                if history := row["artifacts"].get("history"):
                    entries = json.loads(Path(history).read_bytes())["entries"]
                    kinds = {item["code"] for item in entries[-1]["errors"]} if entries else set()
                    if "provider_failure" in kinds:
                        error = "infra_error"
                    elif "invalid_output" in kinds:
                        error = "invalid_output"
                outcome["error_kind"] = error
            outcome["usage"] = self._usage(episode, outcome["usage"])
            results.append(Result(
                manifest_hash=self.batch.digest, build_id=m.build_id, execution_id=episode.execution_id,
                task_id=episode.task_id, trial=episode.trial, attempt=self.config.attempt,
                roles=m.roles, role_config_id=m.role_config_id, scorer_version=self.revision,
                trace_ref=f"restricted/{episode.execution_id}/{self.config.attempt}", **outcome,
            ))
        return results

    def run(self) -> list[dict[str, Any]]:
        """Require explicit live execution and retain the standard AgentFlow results."""
        self.validate()
        cfg = self.config
        m = self.batch.manifest
        if not cfg.live or m.method_id == "fixture" or m.retrieval.implementation == "replay":
            raise ValueError("Live execution requires live=true and a measured schedule")
        if not os.environ.get("OPENAI_API_KEY"):
            raise ValueError("Native roles require OPENAI_API_KEY")
        if cfg.output_dir.exists():
            raise FileExistsError("Use a fresh evaluation directory")
        rows = super().run()
        write_results(self.output_dir, self.export_results(rows))
        return rows

    def preflight(self) -> None:
        """Document authorized replacements before starting any worker."""
        if self.config.attempt > 1:
            record = {
                "manifest_hash": self.batch.digest, "attempt": self.config.attempt,
                "execution_ids": self.settings["execution_ids"],
                "reason": self.config.replacement_reason, "fresh_environment": True,
            }
            (self.output_dir / "replacement.json").write_text(json.dumps(record), encoding="utf-8")


def write_results(directory: Path, results: list[Result]) -> None:
    """Write only complete validated ledgers for the importing project."""
    pending = directory / "results.tmp"
    with pending.open("x", encoding="utf-8") as file:
        for result in results:
            print(result.model_dump_json(), file=file)
    pending.replace(directory / "results.jsonl")
