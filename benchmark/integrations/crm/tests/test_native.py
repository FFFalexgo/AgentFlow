"""Opt-in CRM checks with the pinned native interpreter and scripted models."""

import json
import os
from pathlib import Path

import pytest

from benchmark.integrations.controller import generate_controllers
from benchmark.integrations.native_case import Episode
from tests.evaluator.native_replay import recorded_worker, replay

from ..controllers import DOMAINS, LOOKUP
from ..evaluator import CrmConfig, CrmEvaluator
from ..provider import CrmBenchmark, CrmCase
from .replay import steps

pytestmark = pytest.mark.skipif(
    "NATIVE_CRM_ROOT" not in os.environ, reason="Set NATIVE_CRM_ROOT to the native checkout",
)


def config(tmp_path: Path) -> CrmConfig:
    """Use a local graph directory with the independent native dataset."""
    return CrmConfig(
        dataset_root=Path(os.environ["NATIVE_CRM_ROOT"]), graph_root=tmp_path / "graphs",
        task_ids=("commerce_returns_23",), workers=1, output_dir=tmp_path / "run",
    )


def test_controller(tmp_path):
    cfg = config(tmp_path)
    generate_controllers(cfg.graph_root, DOMAINS, LOOKUP)
    output = cfg.output_dir
    runner = CrmEvaluator(cfg)
    with pytest.raises(ValueError, match="live=true"):
        runner.run()
    assert not output.exists()
    results, model = replay(runner, CrmBenchmark, steps)
    assert [row["native_score"] for row in results] == [1]
    assert json.loads((output / "progress.json").read_bytes())["phase"] == "finished"
    rows = json.loads((output / "summary.json").read_bytes())
    assert [row["native_ids"]["schedule_id"] for row in rows] == [item.execution_id for item in runner.selected]
    assert all(row["registered_benchmark"] == "crm" for row in rows)
    result = results[-1]
    trace = output / "restricted" / runner.selected[-1].execution_id
    report = json.loads((output / "rq3.json").read_bytes())
    assert report["live"] is False
    assert report["trials"]["1"]["W"] == 1
    assert result["checks"]["semantic_0"] == "pass"
    assert not {"submit_referral", "apply_for_credit_card"} & model._tool_names
    assert all(text not in str(model._contexts) for text in (
        runner.selected[-1].task_id, "expected_actions", "user_scenario", "required_documents", "read_log_allowlist",
    ))
    policy = (cfg.dataset_root / "src/tasks/policies/retail_policy.md").read_text("utf-8")
    assert policy in model._contexts[1][-1].content
    native, = json.loads((trace / "traces.json").read_bytes())
    assert native["tools_called"] == ["authenticate_customer", "check_return_eligibility"]
    assert [c["turn"] for c in native["tool_calls_detail"]] == [0, 1]


@pytest.mark.parametrize("fault", ["missing", "wrong", "reverse", "forbidden", "outage", "unasserted", "protected"])
def test_native_crm(tmp_path, fault):
    cfg = config(tmp_path)
    episode = Episode(
        execution_id="fixture", scope_id="retail", task_id="commerce_returns_23", trial=1, required=("action",),
    )
    if fault == "unasserted":
        import yaml

        items = yaml.safe_load((cfg.dataset_root / "src/tasks/retail.yaml").read_bytes())["tasks"]
        task = next(item["id"] for item in items if not item.get("expected_response_semantic"))
        episode = episode.model_copy(update={"task_id": task})
    command = recorded_worker(CrmBenchmark, cfg.interpreter, cfg.dataset_root, episode.task_id, fault)
    case = CrmCase(cfg, episode, tmp_path / "trace", command, "gpt-6.2-sol")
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
