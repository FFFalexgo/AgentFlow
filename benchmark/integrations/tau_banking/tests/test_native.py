"""Opt-in Banking checks with the pinned native interpreter and scripted models."""

import json
import os
from pathlib import Path

import pytest

from benchmark.integrations.exchange import Batch, Episode
from tests.evaluator.native_replay import recorded_worker, replay

from ..evaluator import BankingEvaluator
from ..provider import BankingBenchmark, BankingCase
from .replay import actions, steps

pytestmark = pytest.mark.skipif(
    "EPISODE_REPLAYS" not in os.environ, reason="Set EPISODE_REPLAYS to a prepared Policy2Graph checkout",
)


def paths() -> dict:
    root = Path(os.environ["EPISODE_REPLAYS"])
    harness = root / "benchmark/.upstream/tau"
    manifest = root / "output/benchmark/runs/tau-replay-03/exchange/episode_manifest.json"
    python = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
    return dict(manifest=manifest, dataset_root=harness, python=harness / python)


def test_controller(tmp_path):
    output = tmp_path / "run"
    runner = BankingEvaluator({**paths(), "workers": 1, "output_dir": output})
    with pytest.raises(ValueError, match="live=true"):
        runner.run()
    assert not output.exists()
    results, model = replay(runner, BankingBenchmark, steps)
    assert [row.native_score for row in results] == [1, 0, 1]
    assert json.loads((output / "progress.json").read_bytes())["phase"] == "finished"
    rows = json.loads((output / "summary.json").read_bytes())
    assert [row["native_ids"]["schedule_id"] for row in rows] == [row.execution_id for row in results]
    assert all(row["registered_benchmark"] == "tau_banking" for row in rows)
    result = results[-1]
    trace = output / result.trace_ref
    assert result.checks["semantic_0"] == "pass"
    assert not {"submit_referral", "apply_for_credit_card"} & model._tool_names
    assert all(text not in str(model._contexts) for text in (
        result.task_id, "expected_actions", "user_scenario", "required_documents", "read_log_allowlist",
    ))
    retrieval = json.loads((trace / "retrieval.jsonl").read_bytes())
    assert retrieval["documents"][0]["text"][:80] in model._contexts[1][-1].content


@pytest.mark.parametrize(("task", "verdict", "expected"), [
    ("task_001", "pass", 1), ("task_004", "pass", 0),
    ("task_102", "fail", 0), ("task_102", "missing", None), ("task_102", "outage", None),
])
def test_native_banking(tmp_path, task, verdict, expected):
    config = paths()
    batch = Batch(config["manifest"], None)
    episode = Episode(execution_id="fixture", task_id=task, trial=1, scope_id="banking_knowledge")
    command = recorded_worker(BankingBenchmark, config["python"], config["dataset_root"], task, verdict)
    case = BankingCase(batch, episode, tmp_path / "trace", command)
    try:
        case.open()
        if task == "task_102":
            for n, (name, args) in enumerate(actions(config["dataset_root"], task)):
                case.call(str(n), name, args)
        case.call("reply", "ask_customer", {"message": "I can assist or transfer you."})
        assert case.outcome["native_score"] == expected
        assert case.outcome["termination"] == "USER_STOP"
        if task == "task_001":
            record = json.loads((case.trace / "simulation.json").read_bytes())
            calls = [call for m in record["messages"] for call in m.get("tool_calls") or []]
            assert [(c["name"], c["requestor"]) for c in calls] == [("apply_for_credit_card", "user")]
            assert case.outcome["checks"]["db"] == "pass"
        if task == "task_102":
            assert case.outcome["checks"]["db"] == "pass"
            assert (case.outcome["error_kind"] == "judge_error") == (expected is None)
    finally:
        case.close()
    assert case.process.returncode == 0, (case.trace / "native.log").read_text("utf-8")[-500:]
