"""Background unit-field extraction jobs (step 2.1) that the browser starts and polls."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from construction.run import clean_params, result_of
from construction.run import run as run_pipeline
from construction.unit_graph_file import build_document
from llm.aws_errors import AWSInvocationError
from llm.features import Structure, extract_features
from ruleset.validate import check_dataset

MAX_KEPT_JOBS = 20


@dataclass
class FeatureJob:
    job_id: str
    status: str = "running"
    done: int = 0
    total: int = 0
    message: str = "starting"
    result: dict[str, Any] | None = None
    written: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    error: str | None = None
    started_at: float = field(default_factory=time.time)

    def snapshot(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "job_id": self.job_id,
            "status": self.status,
            "progress": {"done": self.done, "total": self.total, "message": self.message},
        }
        if self.status == "done":
            payload["result"] = self.result
            payload["written"] = self.written
            payload["warnings"] = self.warnings
        if self.status == "error":
            payload["error"] = self.error
        return payload


class FeatureJobs:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, FeatureJob] = {}

    def start(
        self,
        dataset: dict[str, Any],
        model: Any,
        params: dict[str, Any] | None = None,
        generator: dict[str, Any] | None = None,
        store: Callable[[dict[str, Any]], list[str]] | None = None,
    ) -> dict[str, Any]:
        """Check the ruleset and parameters (raises ValidationFailed / ParamsError / FeatureError), then extract in a daemon thread.

        The finished job holds the same result as /compute. `store(document)` writes unit_graph.json somewhere (it returns the
        names written); a failure to store is a warning, the result is still delivered.
        """

        check_dataset(dataset)
        clean_params(params)
        plan = Structure.from_dataset(dataset)
        job = FeatureJob(job_id=uuid.uuid4().hex[:12])
        with self._lock:
            self._jobs[job.job_id] = job
            # only evict finished jobs (never one still "running"), oldest first, beyond the newest MAX_KEPT_JOBS
            finished = sorted((j for j in self._jobs.values() if j.status != "running"), key=lambda j: j.started_at)
            for old in finished[:-MAX_KEPT_JOBS]:
                self._jobs.pop(old.job_id, None)

        def progress(done: int, total: int, message: str) -> None:
            job.done, job.total, job.message = done, total, message

        def run() -> None:
            try:
                fields, warnings = extract_features(plan, model, progress)
                progress(job.total, job.total, "Computing features, scores and nodes")
                done = run_pipeline(dataset, fields, params)
                result = result_of(done)
                document = build_document(done.graph, done.fields, done.scorer.features, generator)
                result["unit_graph"] = document
                if store is not None:
                    try:
                        job.written = store(document)
                    except Exception as error:  # the extraction is expensive; do not lose it because the folder cannot be written
                        warnings = [*warnings, f"unit_graph.json was not written: {error}"]
                job.result, job.warnings, job.status = result, warnings, "done"
            except Exception as error:  # surfaced to the browser, never raised in the thread
                text = str(error) if isinstance(error, AWSInvocationError) else f"{type(error).__name__}: {error}"
                job.error, job.status = text, "error"

        threading.Thread(target=run, name=f"node-features-{job.job_id}", daemon=True).start()
        return job.snapshot()

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
        return job.snapshot() if job else None
