"""Evaluator retries, worker ownership, persistence, and optional CLI reporting."""

import json
import logging
import warnings
from io import StringIO
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier, get_ident
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from evaluator import evaluator as runtime
from evaluator import cli
from evaluator import EvaluationGroup, Evaluator
from evaluator import AgentReport, Benchmark, BenchmarkResult, PreparedCase
from evaluator import ConversationMessage, ConversationTurn
from provider.openrouter_provider import OpenRouterRequestError
from tests.evaluator.model_helpers import ScriptedModel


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


@pytest.mark.parametrize("simulator", [None, "another/simulator", "google/gemma-4-26b-a4b-it"])
def test_smart_dispute_benchmark_uses_one_vertex_config(monkeypatch, capsys, simulator):
    def forbidden(*args, **kwargs):
        raise AssertionError("Dry run must not open model clients.")

    monkeypatch.setattr(runtime.ModelProvider, "open", forbidden)
    overrides = ["--set", f"models.simulator='{simulator}'"] if simulator else []
    assert cli.main([
        "--config", "benchmark/configs/smart_dispute.toml",
        *overrides, "--dry-run",
    ]) == 0
    settings = json.loads(capsys.readouterr().out)
    assert settings["models"] == {"agent": "google/gemma-4-26b-a4b-it", "simulator": simulator or "anthropic/claude-sonnet-5"}
    routing = {
        "agent": {"only": ["google-vertex/global"], "allow_fallbacks": False},
    }
    if simulator == "google/gemma-4-26b-a4b-it":
        routing["simulator"] = routing["agent"]
    assert settings["openrouter_provider"] == routing
    assert Path(settings["provider_config"]) == Path("benchmark/configs/smart_dispute.toml").resolve()


@pytest.mark.parametrize("assignment,message", [
    ('provider_config="config/agents.toml"', "must also be its provider_config file"),
    ('provider_config={}', "provider_config must be a file path"),
    ('openrouter."google/gemma-4-26b-a4b-it".provider.only=["Other"]', "not with --set"),
])
def test_smart_dispute_config_rejects_ambiguous_routing_sources(capsys, assignment, message):
    with pytest.raises(SystemExit) as error:
        cli.main([
            "--config", "benchmark/configs/smart_dispute.toml",
            "--set", assignment, "--dry-run",
        ])
    assert error.value.code == 2
    assert message in capsys.readouterr().err


def test_evaluator_rejects_routing_outside_provider_config():
    with pytest.raises(ValueError, match="openrouter_provider"):
        runtime.EvaluatorConfig.model_validate({"openrouter_provider": {"agent": {"only": ["Cloudflare"]}}})


def test_evaluator_provider_config_requires_a_path():
    config = runtime.EvaluatorConfig.model_validate({"provider_config": "config/agents.toml"})
    assert str(config.provider_config).replace("\\", "/") == "config/agents.toml"
    with pytest.raises(ValueError, match="provider_config"):
        runtime.EvaluatorConfig.model_validate({"provider_config": {"openrouter": {}}})


@pytest.mark.parametrize("permanent", [False, True])
def test_progress_publish_handles_temporary_file_lock(monkeypatch, tmp_path, permanent):
    batch = Evaluator({})
    batch.output_dir = tmp_path
    batch.progress = {"phase": "running"}
    destination = tmp_path / "progress.json"
    destination.write_text('{"phase": "pending"}', encoding="utf-8")
    replace = Path.replace
    attempts = 0

    def locked_replace(path, target):
        nonlocal attempts
        attempts += 1
        if permanent or attempts < 3:
            assert json.loads(destination.read_text()) == {"phase": "pending"}
            raise PermissionError("A reader has the progress file open.")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", locked_replace)
    monkeypatch.setattr(runtime, "sleep", lambda seconds: None)
    if permanent:
        with pytest.raises(PermissionError, match="reader"):
            batch.publish()
        assert attempts == 5
        assert json.loads(destination.read_text()) == {"phase": "pending"}
    else:
        batch.publish()
        assert json.loads(destination.read_text()) == batch.progress
        assert not (tmp_path / "progress.tmp").exists()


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


@pytest.mark.parametrize("source", ["report", "agent", "provider"])
def test_non_retryable_failure_does_not_restart_case(monkeypatch, tmp_path, source):
    class TerminalError(RuntimeError):
        retryable = False

    @contextmanager
    def open_models():
        if source == "provider":
            raise TerminalError("Request retries exhausted.")
        yield {"agent": object()}

    class Case(PreparedCase):
        def evaluate(self, report):
            return BenchmarkResult(execution_id=report.execution_id, score=0)

    class Example(Benchmark):
        def cases(self):
            return ["task"]

        def task_id(self, case):
            return case

        def prepare_case(self, case):
            return Case(text=case, tools=[])

    class Agent:
        def __init__(self, *args, **kwargs):
            pass

        async def run(self, request, tools):
            if source == "agent":
                raise TerminalError("Request retries exhausted.")
            return AgentReport(
                execution_id=request.execution_id, status="needs_review",
                diagnostics={"retryable": False},
            )

    monkeypatch.setattr(runtime, "BaselineDeepAgent", Agent)
    provider = SimpleNamespace(model_ids={"agent": "offline"}, provenance={}, open=open_models)
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Batch(Evaluator):
        def prepare(self):
            return {"example": EvaluationGroup(("task",), [lambda models: Example()])}

    batch = Batch({"output_dir": tmp_path, "agents": ("baseline",), "max_retries": 3})
    if source == "provider":
        with pytest.raises(RuntimeError, match="runner errors"):
            batch.run()
    else:
        batch.run()
    progress = json.loads((tmp_path / "progress.json").read_text())
    attempts = progress["jobs"][0]["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["failed"] is True
    assert attempts[0]["retryable"] is False


@pytest.mark.parametrize("response", [
    AIMessage(content=""),
    AIMessage(content="", additional_kwargs={"reasoning_content": "Thinking."}),
    AIMessage(content="I will check.", tool_calls=[dict(name="lookup", args={}, id="mixed")]),
    AIMessage(content="", invalid_tool_calls=[dict(name="lookup", args="{", id="invalid", error="Invalid JSON")]),
    OpenRouterRequestError("Request retries exhausted."),
])
def test_non_retryable_baseline_failure_cannot_become_a_retry_success(monkeypatch, tmp_path, response):
    opened = []

    class Model(ScriptedModel):
        def _generate(self, messages, **kwargs):
            if isinstance(response, Exception) and len(opened) == 1:
                raise response
            return super()._generate(messages, **kwargs)

    @contextmanager
    def open_models():
        reply = response if isinstance(response, AIMessage) and not opened else AIMessage(content="Done.")
        model = Model(responses=[reply])
        opened.append(model)
        yield {"agent": model}

    class Case(PreparedCase):
        def conversation(self):
            return [ConversationMessage(role="user", content="Help please.")]

        def customer_turn(self, message):
            return ConversationTurn(reply="Continue.", status="active" if message is None else "completed")

        def evaluate(self, report):
            return BenchmarkResult(execution_id=report.execution_id, score=float(report.status == "completed"))

    class Example(Benchmark):
        def cases(self):
            return ["task"]

        def task_id(self, case):
            return case

        def prepare_case(self, case):
            return Case(tools=[])

    provider = SimpleNamespace(model_ids={"agent": "offline"}, provenance={}, open=open_models)
    monkeypatch.setattr(runtime, "ModelProvider", lambda *args, **kwargs: provider)

    class Batch(Evaluator):
        def prepare(self):
            return {"example": EvaluationGroup(("task",), [lambda models: Example()])}

    batch = Batch({"output_dir": tmp_path, "agents": ("baseline",), "max_retries": 3})
    rows = batch.run()
    attempts = batch.progress["jobs"][0]["attempts"]
    assert len(opened) == len(attempts) == 1
    assert attempts[0]["failed"] is True and attempts[0]["retryable"] is False
    assert rows[0]["score"] == 0 and rows[0]["status"] == "failed"
    assert json.loads((tmp_path / "first_attempt_summary.json").read_text()) == rows
