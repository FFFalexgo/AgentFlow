"""Offline checks for native selection, scoring and AgentFlow-owned reports."""

import json
from pathlib import Path

import pytest
from evaluator.registry import load_registry
from pydantic import ValidationError

from benchmark.integrations import scheduled
from benchmark.integrations.controller import generate_controllers
from benchmark.integrations.native_case import Episode, grade
from benchmark.integrations.native_protocol import Channel
from benchmark.integrations.native_report import write_report


@pytest.mark.parametrize(("name", "other", "domain", "lookup"), [
    ("crm", "tau_banking", "retail", "search_policy"),
    ("tau_banking", "crm", "banking_knowledge", "KB_search"),
])
def test_native_selection(monkeypatch, tmp_path, name, other, domain, lookup):
    graphs = tmp_path / "workflows"
    generate_controllers(graphs, (domain,), lookup)
    tasks = {key: {"domain": domain, "required": ["action"]} for key in ("a", "b")}
    monkeypatch.setattr(scheduled, "verify_revision", lambda *args: None)
    monkeypatch.setattr(scheduled.subprocess, "check_output", lambda **kwargs: json.dumps({"tasks": tasks}))
    evaluator = load_registry()[name].load()
    config = dict(dataset_root=tmp_path, graph_root=graphs, num_trials=3)
    runner = evaluator({**config, "task_indices": [1]})
    runner.validate()
    assert runner.graphs[domain].package_root == graphs / domain / "package"
    assert [(e.task_id, e.trial) for e in runner.selected] == [("b", 1), ("b", 2), ("b", 3)]
    assert len({e.execution_id for e in runner.selected}) == 3
    assert evaluator({"dataset_root": tmp_path, "graph_root": graphs}).config.num_trials == 1
    with pytest.raises(ValidationError, match="num_trials"):
        evaluator({**config, "num_trials": 0})
    with pytest.raises(ValidationError):
        evaluator({**config, "benchmark": other})
    with pytest.raises(ValueError, match="Unknown native"):
        evaluator({**config, "task_ids": ["missing"]}).validate()
    with pytest.raises(ValueError, match="Task index"):
        evaluator({**config, "task_indices": [2]}).validate()


def test_duplicate_call_stops_before_business_action(monkeypatch):
    channel = Channel("a")
    request = dict(execution_id="a", seq=1, name="write", arguments={}, call_id="id")
    monkeypatch.setattr("builtins.input", lambda: json.dumps(request))
    channel.receive()
    request["seq"] = 2
    with pytest.raises(ValueError, match="identity"):
        channel.receive()


@pytest.mark.parametrize(("termination", "checks", "expected", "error"), [
    ("USER_STOP", {"db": "pass", "semantic_0": "pass"}, True, None),
    ("USER_STOP", {"db": "fail", "semantic_0": "pass"}, False, None),
    ("MAX_STEPS", {"db": "pass", "semantic_0": "pass"}, False, None),
    ("AGENT_STOP", {"db": "pass"}, None, "judge_error"),
    ("AGENT_STOP", {"semantic_0": "pass"}, None, "infra_error"),
])
def test_mandatory_checks(termination, checks, expected, error):
    episode = Episode(
        task_id="a", execution_id="e1", scope_id="banking_knowledge", trial=1,
        required=("db", "semantic_0"),
    )
    outcome = dict(native_score=1, termination=termination, checks=checks, error_kind=None)
    assert grade(episode, outcome) is expected
    assert outcome["error_kind"] == error


def write_run(path: Path, outcomes: dict[str, list[bool | None]]) -> None:
    """Save a small run with missing jobs omitted from the summary."""
    path.mkdir()
    cfg = dict(
        benchmark="crm", live=False, num_trials=3, scorer_version="fixture", judge_prompt="fixture",
        models={}, simulator="scripted", judge="scripted", timeout=30, max_turns=5,
        conversation_mode="full", node_recursion_limit=10,
    )
    episodes = []
    rows = []
    for key, values in outcomes.items():
        for trial, passed in enumerate(values, 1):
            identity = f"{key}-{trial}"
            episodes.append(dict(
                scope_id="retail", task_id=key, trial=trial, execution_id=identity, required=["forbidden"],
            ))
            if passed is None:
                continue
            native = dict(
                passed=passed, native_score=float(passed), error_kind=None,
                checks={"forbidden": "pass" if passed else "fail"}, termination="stopped",
            )
            rows.append({
                "native_ids": {"schedule_id": identity, "native_task": key, "trial": trial},
                "diagnostics": {"evaluation": {"native": native}},
            })
    for name, data in (("run_settings", cfg), ("trials", episodes), ("summary", rows)):
        (path / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")


def test_schedule_denominator_reliability_and_pairing(tmp_path):
    left, right = tmp_path / "left", tmp_path / "right"
    write_run(left, {"a": [True, False, True], "b": [None, False, False]})
    write_run(right, {"a": [True] * 3, "b": [False] * 3})
    report = write_report(left, right)
    first = report["trials"]["1"]
    assert (first["W"], first["G"], first["N"]) == (1, 1, 2)
    assert first["success_pct"] == first["coverage_pct"] == 50
    assert first["violations"] == 0 and first["unknown_violations"] == 1
    assert report["trials"]["2"]["violations"] == 2
    assert report["reliability"] == dict(complete_tasks=1, incomplete_tasks=1, all_3=0, any_3=1)
    assert report["paired"]["reason"] == "incomplete_schedule"
    assert report["paired"]["losses"] == 1
    assert report["paired"]["ci_low_pp"] is None
    complete = tmp_path / "complete"
    write_run(complete, {"a": [False] * 3, "b": [False] * 3})
    paired = write_report(right, complete)["paired"]
    assert paired["difference_pp"] == 50
    assert (paired["ci_low_pp"], paired["ci_high_pp"]) == (0, 100)


def test_provider_failure_leaves_grade_unavailable(tmp_path):
    directory = tmp_path / "run"
    write_run(directory, {"a": [False] * 3})
    summary = directory / "summary.json"
    rows = json.loads(summary.read_bytes())
    result = directory / "result.json"
    result.write_text(json.dumps({"history": {"entries": [{"errors": [{"code": "provider_failure"}]}]}}))
    rows[0]["result"] = str(result)
    rows[0]["diagnostics"]["evaluation"]["native"]["error_kind"] = "controller_failed"
    summary.write_text(json.dumps(rows))
    first = write_report(directory)["trials"]["1"]
    assert first["G"] == 0 and first["N"] == 1
    assert first["statuses"] == {"infra_error": 1}


def test_observed_usage_is_separate_from_scripted_runs(tmp_path):
    directory = tmp_path / "run"
    write_run(directory, {"a": [True] * 3, "b": [True] * 3})
    assert "resources" not in write_report(directory)["trials"]["1"]
    settings = directory / "run_settings.json"
    settings.write_text(json.dumps({**json.loads(settings.read_bytes()), "live": True}))
    summary = directory / "summary.json"
    rows = json.loads(summary.read_bytes())
    for i, row in enumerate(rows):
        row["diagnostics"]["evaluation"]["native"]["usage"] = [
            {"role": "judge", "tokens": {"prompt_tokens": 10}, "cost": None if i == 0 else 1},
        ]
    summary.write_text(json.dumps(rows))
    usage = write_report(directory)["trials"]["1"]["resources"]["judge"]
    assert usage["input_tokens"] == 20 and usage["output_tokens"] is None
    assert usage["cost"] is None
