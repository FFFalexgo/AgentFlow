"""Offline checks for batch retries, global worker ownership, and CLI selection."""

import json
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier, get_ident
from types import SimpleNamespace

import pytest

from benchmark import experiments
from evaluator import AgentReport, Benchmark, BenchmarkResult, PreparedCase


def test_global_workers_preserve_attempts_and_do_not_retry_valid_zero(monkeypatch, tmp_path):
    barrier = Barrier(2, timeout=10)
    counts, opened, closed = Counter(), [], []

    @contextmanager
    def open_models():
        model = SimpleNamespace(owner=get_ident())
        opened.append(model)
        try:
            yield {"agent": model}
        finally:
            assert model.owner == get_ident()
            closed.append(model)

    class Case(PreparedCase):
        def evaluate(self, report):
            if self.text == "retry" and counts[self.text] == 2:
                raise ValueError("Scripted scoring failure")
            return BenchmarkResult(execution_id=report.execution_id, score=0 if self.text == "zero" else 1)

    class Example(Benchmark):
        def __init__(self, name):
            self.name = name
            counts[name] += 1
            if counts[name] == 1:
                barrier.wait()

        def cases(self):
            return [self.name]

        def task_id(self, case):
            return case

        def prepare_case(self, case):
            return Case(text=case, tools=[])

    class Agent:
        def __init__(self, model, **kwargs):
            self.model = model

        async def run(self, request, tools):
            assert self.model.owner == get_ident()
            if request.text == "retry" and counts["retry"] == 1:
                raise RuntimeError("Scripted agent failure")
            return AgentReport(execution_id=request.execution_id, status="completed")

    monkeypatch.setattr(experiments, "BaselineDeepAgent", Agent)
    provider = SimpleNamespace(model_ids={"agent": "offline"}, provenance={}, open=open_models)
    groups = {name: [lambda models, name=name: Example(name)] for name in ("retry", "zero")}
    rows = experiments.run(groups, provider, tmp_path, agents=("baseline",), workers=2, max_retries=2)
    assert [row["score"] for row in rows] == [1, 0]
    assert counts == {"retry": 3, "zero": 1}
    assert len(opened) == len(closed) == 4
    records = [json.loads(path.read_text()) for path in tmp_path.glob("baseline/*/job_0/attempt_*/execution_*/result.json")]
    assert len(records) == len({record["execution_id"] for record in records}) == 4
    first = json.loads((tmp_path / "first_attempt_summary.json").read_text())
    assert [row["score"] for row in first] == [0, 0]
    progress = json.loads((tmp_path / "progress.json").read_text())
    assert progress["phase"] == "finished"
    assert [len(job["attempts"]) for job in progress["jobs"]] == [3, 1]
    assert "2/2 jobs finished" in experiments.format_progress(progress)
    with pytest.raises(FileExistsError):
        experiments.run(groups, provider, tmp_path, agents=("baseline",))


def test_runner_failure_is_saved_and_not_reported_as_success(tmp_path):
    @contextmanager
    def fail():
        raise ValueError("Model construction failed")
        yield

    provider = SimpleNamespace(model_ids={"agent": "offline"}, provenance={}, open=fail)
    with pytest.raises(RuntimeError, match="runner errors"):
        experiments.run({"broken": [lambda models: None]}, provider, tmp_path, agents=("baseline",), max_retries=1)
    progress = json.loads((tmp_path / "progress.json").read_text())
    assert progress["phase"] == "failed" and len(progress["jobs"][0]["attempts"]) == 2
    assert len(list(tmp_path.glob("baseline/broken/job_0/attempt_*/failure.json"))) == 2


def test_cli_config_overrides_validate_without_clients_or_writes(monkeypatch, tmp_path, capsys):
    from evaluator import ModelProvider

    def forbidden(*args, **kwargs):
        raise AssertionError("Dry run must not open clients")

    monkeypatch.setattr(ModelProvider, "open", forbidden)
    config = Path("benchmark/configs/tau2_test.toml")
    output = tmp_path / "output"
    assert experiments.main(["--config", str(config), "--domains", "retail", "--task-indices", "39", "--workers", "1", "--output-dir", str(output), "--dry-run"]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["tasks"] == {"retail": ["39"]} and settings["workers"] == 1
    assert settings["models"]["simulator"] == "anthropic/claude-sonnet-5"
    assert not output.exists()
    bad = tmp_path / "bad.toml"
    bad.write_text('workers = 0\n', encoding="utf-8")
    with pytest.raises(SystemExit):
        experiments.main(["--config", str(bad), "--dry-run"])
