"""Opt-in CRM checks with the pinned native interpreter and scripted models."""

import json
import os
from pathlib import Path

import pytest

from benchmark.integrations.exchange import Batch
from tests.evaluator.native_replay import recorded_worker, replay

from ..evaluator import CrmEvaluator
from ..provider import CrmBenchmark, CrmCase
from .replay import steps

pytestmark = pytest.mark.skipif(
    "EPISODE_REPLAYS" not in os.environ, reason="Set EPISODE_REPLAYS to a prepared Policy2Graph checkout",
)


def paths() -> dict:
    root = Path(os.environ["EPISODE_REPLAYS"])
    harness = root / "benchmark/.upstream/crm"
    manifest = root / "output/benchmark/runs/crm-replay-03/exchange/episode_manifest.json"
    python = ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
    return dict(manifest=manifest, dataset_root=harness, python=harness / python)


def test_controller(tmp_path):
    output = tmp_path / "run"
    runner = CrmEvaluator({**paths(), "workers": 1, "output_dir": output})
    with pytest.raises(ValueError, match="live=true"):
        runner.run()
    assert not output.exists()
    results, model = replay(runner, CrmBenchmark, steps)
    assert [row.native_score for row in results] == [1]
    assert json.loads((output / "progress.json").read_bytes())["phase"] == "finished"
    rows = json.loads((output / "summary.json").read_bytes())
    assert [row["native_ids"]["schedule_id"] for row in rows] == [row.execution_id for row in results]
    assert all(row["registered_benchmark"] == "crm" for row in rows)
    result = results[-1]
    trace = output / result.trace_ref
    assert result.checks["semantic_0"] == "pass"
    assert not {"submit_referral", "apply_for_credit_card"} & model._tool_names
    assert all(text not in str(model._contexts) for text in (
        result.task_id, "expected_actions", "user_scenario", "required_documents", "read_log_allowlist",
    ))
    retrieval = json.loads((trace / "retrieval.jsonl").read_bytes())
    assert retrieval["documents"][0]["text"] in json.loads(model._contexts[1][-1].content)[0]["text"]
    native, = json.loads((trace / "traces.json").read_bytes())
    assert native["tools_called"] == ["authenticate_customer", "check_return_eligibility"]
    assert [c["turn"] for c in native["tool_calls_detail"]] == [0, 1]


@pytest.mark.parametrize("fault", ["missing", "wrong", "reverse", "forbidden", "outage", "unasserted", "protected"])
def test_native_crm(tmp_path, fault):
    config = paths()
    batch = Batch(config["manifest"], None)
    episode, = batch.manifest.episodes
    if fault == "unasserted":
        import yaml

        items = yaml.safe_load((config["dataset_root"] / "src/tasks/retail.yaml").read_bytes())["tasks"]
        task = next(item["id"] for item in items if not item.get("expected_response_semantic"))
        episode = episode.model_copy(update={"task_id": task})
    command = recorded_worker(CrmBenchmark, config["python"], config["dataset_root"], episode.task_id, fault)
    case = CrmCase(batch, episode, tmp_path / "trace", command)
    calls = [
        ("authenticate_customer", {"customer_id": "CUST-501", "pin": "1234"}),
        ("check_return_eligibility", {"order_id": "other" if fault == "wrong" else "ORD-9002"}),
    ]
    if fault == "reverse":
        calls.reverse()
    elif fault == "missing":
        calls.pop()
    elif fault == "forbidden":
        calls.append(("process_return", {}))
    try:
        case.open()
        for index, (name, args) in enumerate(calls):
            reply = case.call(str(index), name, args)
            assert case.call(str(index), name, args) == reply
        case.call("reply", "ask_customer", {"message": "Please confirm."})
        case.call("final", "ask_customer", {"message": "I cannot return that order."})
        assert case.outcome is not None
        record, = json.loads((case.trace / "traces.json").read_bytes())
        assert len(record["tool_calls_detail"]) == len(calls)
        if fault == "unasserted":
            assert record["response_judge"] is None
        elif fault == "outage":
            assert case.outcome["native_score"] is None
            assert case.outcome["error_kind"] == "judge_error"
        else:
            key = {
                "missing": "action", "wrong": "args", "reverse": "order",
                "forbidden": "forbidden", "protected": "collateral",
            }[fault]
            assert case.outcome["checks"][key] == "fail"
            assert case.outcome["native_score"] == 0
            if fault == "forbidden":
                assert record["tool_calls_detail"][-1]["ok"] is False
    finally:
        case.close()
    assert case.process.returncode == 0, (case.trace / "native.log").read_text("utf-8")[-500:]
