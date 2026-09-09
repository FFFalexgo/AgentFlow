"""Shared result output tested without importing a benchmark integration."""

import json
from pathlib import Path

import pytest

from evaluator import AgentReport, BenchmarkResult, BenchmarkRun, save_results, save_summary


@pytest.mark.parametrize("native_id_key", ["task_id", "example_id"])
@pytest.mark.parametrize("num_trials", [1, 2])
def test_results_preserve_native_identity_trials_and_failures(tmp_path, num_trials, native_id_key):
    identities = [
        {"index": index, native_id_key: task_id, "trial": trial}
        for index, task_id in [(2, "gamma"), (0, "alpha")]
        for trial in range(num_trials)
    ]
    run_ids = [f"sample:{item[native_id_key]}:trial{item['trial']}" for item in identities]
    run = BenchmarkRun(
        agent_reports=tuple(AgentReport(
            run_id=run_id,
            status="failed" if item["index"] == 0 else "completed",
            output="Answer",
            history=({"type": "ai", "data": {"content": "Answer"}},),
        ) for run_id, item in zip(run_ids, identities)),
        benchmark_results=tuple(BenchmarkResult(
            run_id=run_id,
            native_ids=item,
            score=0.0,
            terminal_reason="agent_error" if item["index"] == 0 else "agent_stop",
        ) for run_id, item in zip(run_ids, identities)),
    )
    output = tmp_path / "results"
    summary = save_results(run, output, {"benchmark": "fixture"})
    assert json.loads((output / "summary.json").read_text()) == summary
    for run_id, item, entry in zip(run_ids, identities, summary, strict=True):
        expected = output / f"task_{item['index']}"
        if num_trials > 1:
            expected /= f"trial_{item['trial']}"
        assert Path(entry["result"]) == expected / "result.json"
        result = json.loads(Path(entry["result"]).read_text())
        assert result["native_ids"] == item
        assert result["index"] == item["index"]
        assert result["trial"] == item["trial"]
        assert result["run_id"] == run_id
        assert result["history"][0]["data"]["content"] == "Answer"
        assert result["status"] == ("failed" if item["index"] == 0 else "completed")
        assert "history" not in entry
    assert not list(output.rglob("conversation.json"))
    original = (output / "summary.json").read_bytes()
    with pytest.raises(FileExistsError):
        save_results(run, output, {})
    assert (output / "summary.json").read_bytes() == original
    combined = save_summary(summary, tmp_path)
    assert json.loads(combined.read_text()) == summary


def test_results_include_artifact_history_and_default_trial(tmp_path):
    history = tmp_path / "node-history.json"
    history.write_text(json.dumps({"entries": [{"status": "completed"}]}))
    run = BenchmarkRun(
        agent_reports=(AgentReport(run_id="native", status="completed", artifacts={"history": str(history)}),),
        benchmark_results=(BenchmarkResult(run_id="native", native_ids={"index": 7}, score=1.0),),
    )
    summary = save_results(run, tmp_path / "results", {})
    result = json.loads(Path(summary[0]["result"]).read_text())
    assert result["history"] == {"entries": [{"status": "completed"}]}
    assert result["trial"] == 0


def test_results_require_source_index_instead_of_inventing_counter(tmp_path):
    run = BenchmarkRun(
        agent_reports=(AgentReport(run_id="native", status="completed"),),
        benchmark_results=(BenchmarkResult(run_id="native", native_ids={"example_id": "native"}, score=1.0),),
    )
    with pytest.raises(ValueError, match="source index"):
        save_results(run, tmp_path / "results", {})
    assert not (tmp_path / "results").exists()
