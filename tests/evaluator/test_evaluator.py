"""Evaluator retries, worker ownership, persistence, and optional CLI reporting."""

import json
import logging
import warnings
from io import StringIO
from collections import Counter
from contextlib import contextmanager
from threading import Barrier, get_ident
from types import SimpleNamespace

import pytest

from evaluator import evaluator as runtime
from evaluator import cli
from evaluator import EvaluationGroup, Evaluator
from evaluator import AgentReport, Benchmark, BenchmarkResult, PreparedCase


@pytest.mark.parametrize("benchmark,overrides,group,expected,roles", [
    ("sop_bench", ["--set", "task_indices=[3, 1]"], "referral_abuse_detection_v2", ["3", "1"], {"agent"}),
    ("sop_bench", ["--benchmark=sop_bench", "--set", "task_indices=[3]"], "referral_abuse_detection_v2", ["3"], {"agent"}),
    ("smart_dispute", ["--set", "task_indices=[3, 1]"], "cce0001", ["3", "1"], {"agent", "simulator"}),
    ("smart_dispute", ["--set", 'task_ids=["p06_us_authorized_user_end"]'], "cce0001", ["5"], {"agent", "simulator"}),
])
def test_dry_run_resolves_tasks_and_roles_without_clients_or_output(monkeypatch, tmp_path, capsys, benchmark, overrides, group, expected, roles):
    def forbidden(*args, **kwargs):
        raise AssertionError("Dry run must not open model clients.")

    monkeypatch.setattr(runtime.ModelProvider, "open", forbidden)
    output = tmp_path / "output"
    assert cli.main([
        "--config", f"benchmark/configs/{benchmark}.toml", *overrides,
        "--set", f"output_dir='{output}'", "--dry-run",
    ]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["benchmark"] == benchmark
    assert settings["tasks"] == {group: expected}
    assert set(settings["models"]) == roles and not output.exists()


@pytest.mark.parametrize("use_cli", [False, True])
def test_global_workers_preserve_attempts_and_do_not_retry_valid_zero(monkeypatch, tmp_path, capsys, use_cli):
    barrier = Barrier(2, timeout=10)
    counts, opened, closed = Counter(), [], []

    @contextmanager
    def open_models():
        warnings.warn(
            "reasoning_effort is not supported for model fixture; ignoring.",
            UserWarning,
        )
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
            assert runtime.current_runtime_event_context().startswith(
                f"baseline/{request.text}/{request.text} (attempt "
            )
            if request.text == "retry" and counts["retry"] == 1:
                raise RuntimeError("Scripted agent failure")
            return AgentReport(execution_id=request.execution_id, status="completed")

    monkeypatch.setattr(runtime, "BaselineDeepAgent", Agent)
    provider = SimpleNamespace(model_ids={"agent": "offline"}, provenance={}, open=open_models)
    groups = {name: [lambda models, name=name: Example(name)] for name in ("retry", "zero")}
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Batch(Evaluator):
        def prepare(self):
            return {name: EvaluationGroup((name,), factories) for name, factories in groups.items()}

        def preflight(self):
            warnings.warn(
                "reasoning_effort is not supported for model fixture; ignoring.",
                UserWarning,
            )

    config = {"output_dir": tmp_path, "agents": ("baseline",), "workers": 2, "max_retries": 2}
    batch = Batch(config)
    with pytest.warns(UserWarning, match="reasoning_effort is not supported") as caught:
        rows = cli.run_with_progress(batch) if use_cli else batch.run()
    assert len(caught) == 1
    captured = capsys.readouterr()
    printed = captured.out
    if use_cli:
        assert "Batch finished: 2/2 tasks finished" in printed
        assert printed.count(" completed | score=") == 2
        assert "baseline/retry/retry completed | score=100.00%" in printed
        assert "baseline/zero/zero completed | score=0.00%" in printed
    else:
        assert printed == ""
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
    with pytest.raises(FileExistsError):
        Batch(config).run()


def test_rich_progress_reports_events_status_and_task_completions(monkeypatch):
    monkeypatch.setenv("TERM", "xterm-256color")
    output = StringIO()
    console = cli.Console(
        file=output,
        force_terminal=True,
        force_interactive=True,
        color_system=None,
        width=120,
    )
    running = {
        "agent": "agentflow",
        "group": "paystub",
        "job": 0,
        "task_id": "1",
        "state": "running",
        "attempts": [{"attempt": 1, "state": "running"}],
    }
    finished = {
        "agent": "agentflow",
        "group": "paystub",
        "job": 1,
        "task_id": "2",
        "state": "finished",
        "failed": False,
        "attempts": [{
            "attempt": 1,
            "state": "finished",
            "outcomes": [{"score": 0.5}],
        }],
    }
    monkeypatch.setattr(cli, "Console", lambda **kwargs: console)
    display = cli.ProgressDisplay()

    with runtime._runtime_event_context("agentflow/paystub/1", attempt=1):
        with cli._route_runtime_events(display):
            warnings.warn("hook recovered", UserWarning)
            logger = logging.getLogger("test.evaluator.progress")
            logger.warning("repeated hook warning")
            logger.warning("repeated hook warning")
    display.update({"jobs": [running, finished]})
    running.update(
        state="finished",
        failed=False,
        attempts=[{
            "attempt": 1,
            "state": "finished",
            "outcomes": [{"score": 1.0}],
        }],
    )
    display.update({"jobs": [running, finished]})
    display.stop()

    rendered = output.getvalue()
    assert "Evaluator" in rendered
    assert "1/2" in rendered and "2/2" in rendered
    assert "Runtime events" in rendered
    assert "Status:" in rendered
    assert "WARNING" in rendered
    assert "[agentflow/paystub/1 (attempt 1)]" in rendered
    assert "UserWarning" in rendered
    assert "progress:" in rendered
    assert "hook recovered" in rendered
    assert "repeated hook warning" in rendered
    assert "(x2)" in rendered
    assert "running=1" in rendered
    assert "retrying=0" not in rendered
    assert "score=50.00%" in rendered
    assert "score=75.00%" in rendered


def test_runner_failure_is_saved_and_not_reported_as_success(monkeypatch, tmp_path):
    def fail():
        raise ValueError("Model construction failed")

    provider = SimpleNamespace(model_ids={"agent": "offline"}, provenance={}, open=fail)
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Broken(Evaluator):
        def prepare(self):
            return {"broken": EvaluationGroup(("task",), [lambda models: None])}

    with pytest.raises(RuntimeError, match="runner errors"):
        Broken({"output_dir": tmp_path, "agents": ("baseline",), "max_retries": 1}).run()
    progress = json.loads((tmp_path / "progress.json").read_text())
    assert progress["phase"] == "failed" and len(progress["jobs"][0]["attempts"]) == 2
    assert len(list(tmp_path.glob("baseline/broken/job_0/attempt_*/failure.json"))) == 2
