"""Opt-in Banking checks with the pinned native interpreter and scripted models."""

import json
import os
from pathlib import Path

import pytest

from benchmark.integrations.controller import generate_controllers
from benchmark.integrations.native_case import Episode
from tests.evaluator.native_replay import recorded_worker, replay

from ..controllers import DOMAINS, LOOKUP
from ..evaluator import BankingConfig, BankingEvaluator
from ..provider import BankingBenchmark, BankingCase
from .replay import actions, steps

pytestmark = pytest.mark.skipif(
    "NATIVE_TAU_ROOT" not in os.environ, reason="Set NATIVE_TAU_ROOT to the native checkout",
)


def config(tmp_path: Path) -> BankingConfig:
    """Use a local graph directory with the independent native dataset."""
    return BankingConfig(
        dataset_root=Path(os.environ["NATIVE_TAU_ROOT"]), graph_root=tmp_path / "graphs",
        task_ids=("task_001", "task_004", "task_102"), workers=1, output_dir=tmp_path / "run",
    )


def test_controller(tmp_path):
    cfg = config(tmp_path)
    generate_controllers(cfg.graph_root, DOMAINS, LOOKUP)
    output = cfg.output_dir
    runner = BankingEvaluator(cfg)
    with pytest.raises(ValueError, match="live=true"):
        runner.run()
    assert not output.exists()
    results, model = replay(runner, BankingBenchmark, steps)
    assert [row["native_score"] for row in results] == [1, 0, 1]
    assert json.loads((output / "progress.json").read_bytes())["phase"] == "finished"
    rows = json.loads((output / "summary.json").read_bytes())
    assert [row["native_ids"]["schedule_id"] for row in rows] == [item.execution_id for item in runner.selected]
    assert all(row["registered_benchmark"] == "tau_banking" for row in rows)
    result = results[-1]
    trace = output / "restricted" / runner.selected[-1].execution_id
    report = json.loads((output / "rq3.json").read_bytes())
    assert report["live"] is False
    assert report["trials"]["1"]["W"] == 2
    assert result["checks"]["semantic_0"] == "pass"
    assert not {"submit_referral", "apply_for_credit_card"} & model._tool_names
    assert all(text not in str(model._contexts) for text in (
        runner.selected[-1].task_id, "expected_actions", "user_scenario", "required_documents", "read_log_allowlist",
    ))
    assert "KB_search" in model._tool_names
    assert (trace / "simulation.json").is_file()


@pytest.mark.parametrize(("task", "verdict", "expected"), [
    ("task_001", "pass", 1), ("task_004", "pass", 0),
    ("task_102", "fail", 0), ("task_102", "missing", None), ("task_102", "outage", None),
])
def test_native_banking(tmp_path, task, verdict, expected):
    cfg = config(tmp_path)
    episode = Episode(
        execution_id="fixture", scope_id="banking_knowledge", task_id=task, trial=1,
        required=("db", "semantic_0") if task == "task_102" else ("action",) if task == "task_004" else ("db",),
    )
    command = recorded_worker(BankingBenchmark, cfg.interpreter, cfg.dataset_root, task, verdict)
    case = BankingCase(cfg, episode, tmp_path / "trace", command, "gpt-6.2-sol")
    try:
        case.open()
        if task == "task_102":
            for n, (name, args) in enumerate(actions(cfg.dataset_root, task)):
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
