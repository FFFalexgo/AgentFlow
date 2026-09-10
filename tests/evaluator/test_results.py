"""Shared result output tested without importing a benchmark integration."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from evaluator import AgentReport, BenchmarkResult, BenchmarkRun, save_run_results, save_summary
from evaluator.results import create_eval_run_dir


def test_concurrent_run_allocation_uses_timestamp_and_sequence(tmp_path, monkeypatch):
    from datetime import datetime, timezone

    import evaluator.results as results_module

    class FrozenClock:
        @classmethod
        def now(cls, tz):
            return datetime(2026, 9, 9, 14, 30, 12, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(results_module, "datetime", FrozenClock)

    def allocate():
        return create_eval_run_dir("policy", results_root=tmp_path)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(allocate) for _ in range(8)]
        outputs = [future.result() for future in futures]
    assert {output.name for output in outputs} == {
        f"eval_20260909_143012_{sequence:04d}" for sequence in range(1, 9)
    }
    for output in outputs:
        assert (output / "cases").is_dir()


def test_explicit_run_reservation_never_reuses_a_directory(tmp_path):
    output = create_eval_run_dir("policy", results_root=tmp_path, eval_run_id="external-id")
    assert output.name == "external-id"
    with pytest.raises(FileExistsError):
        create_eval_run_dir("policy", results_root=tmp_path, eval_run_id="external-id")
    assert list(output.iterdir()) == [output / "cases"]


def test_allocation_uses_utc_and_default_results_root(monkeypatch, tmp_path):
    from datetime import datetime, timedelta, timezone

    import evaluator.results as results_module

    instant = datetime(2026, 9, 5, 10, 30, 12, tzinfo=timezone(timedelta(hours=-4)))

    class FrozenClock:
        @classmethod
        def now(cls, tz):
            return instant.astimezone(tz)

    monkeypatch.setattr(results_module, "datetime", FrozenClock)
    monkeypatch.chdir(tmp_path)
    path = create_eval_run_dir("policy")
    assert path == tmp_path / "benchmark" / "results" / "policy" / "eval_20260905_143012_0001"
    assert (path / "cases").is_dir()
    assert create_eval_run_dir("policy").name == "eval_20260905_143012_0002"


@pytest.mark.parametrize("invalid", ["", ".", "..", "a/b", "a\\b", "/absolute", "C:drive", "NUL", "trailing.", "trailing ", "bad\x00name"])
@pytest.mark.parametrize("field", ["policy_id", "eval_run_id"])
def test_run_path_rejects_nonportable_names(tmp_path, field, invalid):
    arguments = {"policy_id": "policy", "eval_run_id": "fixed", field: invalid}
    with pytest.raises(ValueError, match=field):
        create_eval_run_dir(**arguments, results_root=tmp_path)
    assert list(tmp_path.iterdir()) == []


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
            execution_id=execution_id,
            status="failed" if item["index"] == 0 else "completed",
            output="Answer",
            history=({"type": "ai", "data": {"content": "Answer"}},),
        ) for execution_id, item in zip(run_ids, identities)),
        benchmark_results=tuple(BenchmarkResult(
            execution_id=execution_id,
            native_ids=item,
            score=0.0,
            terminal_reason="agent_error" if item["index"] == 0 else "agent_stop",
        ) for execution_id, item in zip(run_ids, identities)),
    )
    output = tmp_path / "results"
    summary = save_run_results(run, output, {"benchmark": "policy"})
    assert json.loads((output / "summary.json").read_text()) == summary
    for execution_id, item, entry in zip(run_ids, identities, summary, strict=True):
        expected = output / f"task_{item['index']}"
        if num_trials > 1:
            expected /= f"trial_{item['trial']}"
        assert Path(entry["result"]) == expected / "result.json"
        result = json.loads(Path(entry["result"]).read_text())
        assert result["native_ids"] == item
        assert "task_id" not in result
        assert result["index"] == item["index"]
        assert result["trial"] == item["trial"]
        assert result["execution_id"] == execution_id
        assert result["history"][0]["data"]["content"] == "Answer"
        assert result["status"] == ("failed" if item["index"] == 0 else "completed")
        assert "history" not in entry
    assert not list(output.rglob("conversation.json"))
    original = (output / "summary.json").read_bytes()
    with pytest.raises(FileExistsError):
        save_run_results(run, output, {})
    assert (output / "summary.json").read_bytes() == original
    combined = save_summary(summary, tmp_path)
    assert json.loads(combined.read_text()) == summary


def test_results_include_artifact_history_and_default_trial(tmp_path):
    history = tmp_path / "node-history.json"
    history.write_text(json.dumps({"entries": [{"status": "completed"}]}))
    run = BenchmarkRun(
        agent_reports=(AgentReport(execution_id="native", status="completed", artifacts={"history": str(history)}),),
        benchmark_results=(BenchmarkResult(execution_id="native", native_ids={"index": 7}, score=1.0),),
    )
    summary = save_run_results(run, tmp_path / "results", {})
    result = json.loads(Path(summary[0]["result"]).read_text())
    assert result["history"] == {"entries": [{"status": "completed"}]}
    assert result["trial"] == 0


def test_results_require_source_index_instead_of_inventing_counter(tmp_path):
    run = BenchmarkRun(
        agent_reports=(AgentReport(execution_id="native", status="completed"),),
        benchmark_results=(BenchmarkResult(execution_id="native", native_ids={"example_id": "native"}, score=1.0),),
    )
    with pytest.raises(ValueError, match="source index"):
        save_run_results(run, tmp_path / "results", {})
    assert not (tmp_path / "results").exists()
